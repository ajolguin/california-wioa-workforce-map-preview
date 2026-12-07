"""Load and validate sources/orientation-sources.json."""
import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .adapters import ADAPTERS

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "sources" / "orientation-sources.json"
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DELIVERY = {"In person", "Online", "from-source"}
REQUIRED = {
    "tribe": ("url",), "ics": ("url",), "jsonld": (), "mec": ("url", "eventId", "calendarUrl"),
    "sitemap": ("sitemapUrl", "urlPattern"), "watch": ("url",),
}
URL_KEYS = ("url", "page", "calendarUrl", "sitemapUrl")
REGEX_KEYS = ("include", "exclude", "urlMustMatch", "descriptionMustMatch", "urlPattern", "pattern")


class RegistryError(ValueError):
    pass


def https(value, where):
    parts = urlsplit(value.replace("{month", "month").replace("}", ""))
    if parts.scheme != "https" or not parts.hostname:
        raise RegistryError(f"{where}: expected an https URL, got {value!r}")


def validate(source, defaults):
    merged = {**defaults, **source}
    sid = merged.get("id", "")
    where = f"source {sid or '(missing id)'}"
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,47}", sid):
        raise RegistryError(f"{where}: id must be 2-48 lowercase letters, digits or hyphens")
    adapter = merged.get("adapter")
    if adapter not in REQUIRED:
        raise RegistryError(f"{where}: unknown adapter {adapter!r}")
    for key in REQUIRED[adapter]:
        if not merged.get(key):
            raise RegistryError(f"{where}: {key} is required for the {adapter} adapter")
    if adapter == "jsonld" and not (merged.get("pages") or merged.get("url")):
        raise RegistryError(f"{where}: jsonld needs pages or url")
    if merged.get("status") not in {"active", "paused"}:
        raise RegistryError(f"{where}: status must be active or paused")
    if not merged.get("organizer"):
        raise RegistryError(f"{where}: organizer is required")
    for key in URL_KEYS:
        if merged.get(key):
            https(merged[key], f"{where} {key}")
    for page in merged.get("pages", []):
        https(page, f"{where} pages")
    for key in REGEX_KEYS:
        if merged.get(key):
            try:
                re.compile(merged[key])
            except re.error as error:
                raise RegistryError(f"{where}: {key} is not a valid regular expression ({error})") from None
    if adapter == "sitemap" and "(?P<date>" not in merged["urlPattern"]:
        raise RegistryError(f"{where}: urlPattern must capture (?P<date>...)")
    if not isinstance(merged.get("centerIds", []), list):
        raise RegistryError(f"{where}: centerIds must be a list")
    if adapter == "watch":
        return merged
    if adapter not in ADAPTERS:
        raise RegistryError(f"{where}: adapter {adapter!r} is not implemented")
    if not merged.get("venue"):
        raise RegistryError(f"{where}: venue (the name shown on each listing) is required")
    if not str(merged.get("county", "")).endswith(" County"):
        raise RegistryError(f"{where}: county must end in ' County'")
    if merged.get("delivery") not in DELIVERY:
        raise RegistryError(f"{where}: delivery must be one of {sorted(DELIVERY)}")
    override = merged.get("addressOverride")
    if override is not None:
        if not all(override.get(k) for k in ("address", "city", "zip")) or not re.fullmatch(r"9\d{4}", override["zip"]):
            raise RegistryError(f"{where}: addressOverride needs address, city and a California ZIP")
    for value in merged.get("closures", []):
        date.fromisoformat(value)
    if set(merged.get("expectedWeekdays", [])) - set(WEEKDAYS):
        raise RegistryError(f"{where}: expectedWeekdays uses {', '.join(WEEKDAYS)}")
    for check in merged.get("confirm", []):
        https(check.get("url", ""), f"{where} confirm")
        re.compile(check["mustMatch"])
    for key in ("horizonDays", "maxStaleDays", "minUpcoming", "maxPages"):
        if key in merged and (not isinstance(merged[key], int) or merged[key] < 0):
            raise RegistryError(f"{where}: {key} must be a non-negative integer")
    if not 1 <= merged["horizonDays"] <= 120:
        raise RegistryError(f"{where}: horizonDays must be between 1 and 120")
    return merged


def load_registry(path=REGISTRY):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schemaVersion") != 1 or not isinstance(data.get("sources"), list):
        raise RegistryError("Unsupported registry format")
    defaults = data.get("defaults", {})
    sources = [validate(source, defaults) for source in data["sources"]]
    ids = [s["id"] for s in sources]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        raise RegistryError(f"Duplicate source ids: {', '.join(sorted(duplicates))}")
    for source in sources:
        for other in sources:
            if other is not source and other["id"].startswith(source["id"] + "-") and source["adapter"] != "watch":
                raise RegistryError(f"Source id {other['id']} starts with {source['id']}-; listing ids would collide")
    return sources, data.get("reviewedCandidates", [])
