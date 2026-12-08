#!/usr/bin/env python3
"""Daily auto-update for GodKerwin/sidestore-source.

Fetches the latest release of each app from its upstream source, compares
with source.json, and updates version / date / downloadURL / size / sha256
when a newer version appears. Never writes a null date or a dead link:
- an app whose upstream is unreachable or has no release is skipped and
  the existing entry is kept as-is;
- an app whose new IPA URL does not return HTTP 200 is skipped;
- Coda is only (re-)added when its GitHub release actually exists again.

Usage: python3 scripts/update_source.py [--check-only]
  --check-only: print what would change, do not write source.json.
"""
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE_PATH = ROOT / "source.json"
GHFAST = "https://ghfast.top/https://github.com"
# In GitHub Actions, GITHUB_TOKEN is provided by the runner and raises the
# unauthenticated API rate limit (60/hr) to 5,000/hr. Locally it is optional.
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")


def http_json(url, timeout=25):
    headers = {"User-Agent": "sidestore-source-updater",
               "Accept": "application/vnd.github+json"}
    if "api.github.com" in url and GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def http_text(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": "sidestore-source-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode()


def head_ok(url, timeout=25):
    req = urllib.request.Request(url, method="HEAD",
                                 headers={"User-Agent": "sidestore-source-updater"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200 and int(r.headers.get("Content-Length") or 0) > 0
    except Exception:
        return False


def gh_release(owner, repo):
    return http_json(f"https://api.github.com/repos/{owner}/{repo}/releases/latest")


def ipa_asset(release, suffix):
    for a in release.get("assets", []):
        if a["name"].endswith(suffix):
            return a
    return None


def norm_date(s):
    # "2026-12-05T20:24:48+00:00" -> "2026-12-05T20:24:48Z"
    return s.replace("+00:00", "Z") if s else s


def official_source(url):
    """Camlo / Erosion-CN publish their own AltStore source json."""
    data = http_json(url)
    app = data["apps"][0]
    v = app["versions"][0]
    return {
        "version": app["version"],
        "buildVersion": v.get("buildVersion"),
        "date": norm_date(v["date"]),
        "downloadURL": v["downloadURL"],
        "size": int(v["size"]),
        "sha256": v.get("sha256"),
        "minOSVersion": v.get("minOSVersion"),
        "versionDescription": (v.get("localizedDescription") or "")[:200],
    }


def fetch_camlo():
    return official_source(
        "https://raw.githubusercontent.com/Kianuni/Camlo/main/repo_cn.json")


def fetch_erosion():
    return official_source(
        "https://raw.githubusercontent.com/Kianuni/Erosion-CN/main/apps.json")


def fetch_guoduo():
    data = http_json("https://dl.oneduo.app/guoduo/guoduo.json")
    a = data["apps"][0]  # latest first
    return {
        "version": a["version"],
        "buildVersion": None,
        "date": norm_date(a["versionDate"]),
        "downloadURL": a["downloadURL"],
        "size": int(a["size"]),
        "sha256": None,
        "minOSVersion": None,
        "versionDescription": (a.get("versionDescription") or "").split("\n")[0][:200],
    }


def fetch_swipt():
    # Swipt has no stable release yet, only a nightly prerelease.
    # Its own altstore.json (published with every nightly) is the
    # authoritative source for version / build / date / size / sha256.
    data = http_json(
        "https://github.com/swipt-automation/swipt/releases/download/nightly/altstore.json")
    app = data["apps"][0]
    v = app["versions"][0]
    return {
        "version": v["version"],
        "buildVersion": str(v.get("buildVersion")) if v.get("buildVersion") else None,
        "date": norm_date(v["date"]),
        "downloadURL": f"{GHFAST}/swipt-automation/swipt/releases/download/nightly/Swipt.ipa",
        "size": int(v["size"]),
        "sha256": v.get("sha256"),
        "minOSVersion": v.get("minOSVersion"),
        "versionDescription": f"Swipt {v['version']} (Build {v.get('buildVersion')}) Nightly",
    }


def fetch_feather():
    rel = gh_release("claration", "feather")
    asset = ipa_asset(rel, "Feather.ipa")
    if not asset:
        raise ValueError("no Feather.ipa asset in Feather latest release")
    return {
        "version": rel["tag_name"].lstrip("v"),
        "buildVersion": None,
        "date": norm_date(rel["published_at"]),
        "downloadURL": f"{GHFAST}/claration/feather/releases/download/{rel['tag_name']}/{asset['name']}",
        "size": int(asset["size"]),
        "sha256": None,
        "minOSVersion": "16.0",
        "versionDescription": f"Feather v{rel['tag_name'].lstrip('v')}",
    }


def fetch_rubyreel():
    rel = gh_release("mengangs", "RubyReel")
    asset = ipa_asset(rel, "-unsigned.ipa")
    if not asset:
        raise ValueError("no unsigned IPA asset in RubyReel latest release")
    sha = None
    m = re.search(r"([0-9a-f]{64})", rel.get("body") or "")
    if m:
        sha = m.group(1)
    build = None
    try:
        readme = http_text("https://raw.githubusercontent.com/mengangs/RubyReel/main/README.md")
        m2 = re.search(r"当前正式版本.*Build\s*`(\d+)`", readme)
        if m2:
            build = m2.group(1)
    except Exception:
        pass
    return {
        "version": rel["tag_name"].lstrip("v"),
        "buildVersion": build,
        "date": norm_date(rel["published_at"]),
        "downloadURL": f"{GHFAST}/mengangs/RubyReel/releases/download/{rel['tag_name']}/{asset['name']}",
        "size": int(asset["size"]),
        "sha256": sha,
        "minOSVersion": "26.0",
        "versionDescription": f"RubyReel v{rel['tag_name'].lstrip('v')} (Build {build})" if build else f"RubyReel v{rel['tag_name'].lstrip('v')}",
    }


def fetch_coda():
    """Only returns data when Coda actually has a GitHub release again."""
    try:
        rel = gh_release("Wow-CaiCai", "Coda")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    asset = None
    for a in rel.get("assets", []):
        if a["name"].endswith(".ipa"):
            asset = a
            break
    if not asset:
        return None
    return {
        "version": rel["tag_name"].lstrip("v"),
        "buildVersion": None,
        "date": norm_date(rel["published_at"]),
        "downloadURL": f"{GHFAST}/Wow-CaiCai/Coda/releases/download/{rel['tag_name']}/{asset['name']}",
        "size": int(asset["size"]),
        "sha256": None,
        "minOSVersion": "16.0",
        "versionDescription": f"Coda v{rel['tag_name'].lstrip('v')}",
    }


CODA_TEMPLATE = {
    "name": "Coda",
    "bundleIdentifier": "wow.caicai.coda",
    "developerName": "Wow-CaiCai",
    "subtitle": "多音源聚合音乐客户端",
    "localizedDescription": "Coda：面向 Mac、iPhone 与 iPad 的原生 SwiftUI 音乐客户端，在同一界面搜索、收藏、播放网易云音乐、QQ 音乐、酷狗音乐与汽水音乐。iOS 包为未签名 IPA，需要用自己的证书签名安装。",
    "iconURL": "https://cdn.jsdelivr.net/gh/ztoooooo/sidestore@main/icons/coda.png",
}

FETCHERS = {
    "Camlo": fetch_camlo,
    "Erosion-CN": fetch_erosion,
    "GuoDuo": fetch_guoduo,
    "RubyReel": fetch_rubyreel,
    "Swipt": fetch_swipt,
    "Feather": fetch_feather,
}


def apply_update(app, latest):
    """Update one app entry in place. Returns True if anything changed."""
    changed = False
    cur = app["versions"][0]
    if app.get("version") == latest["version"] and cur.get("date") == latest["date"]:
        return False
    if not latest["date"] or not latest["downloadURL"]:
        raise ValueError(f"{app['name']}: latest has no date/downloadURL, refusing")
    if not head_ok(latest["downloadURL"]):
        raise ValueError(f"{app['name']}: new IPA URL not reachable, refusing: {latest['downloadURL']}")
    app["version"] = latest["version"]
    app["versionDate"] = latest["date"]
    app["downloadURL"] = latest["downloadURL"]
    app["size"] = latest["size"]
    if latest.get("versionDescription"):
        app["versionDescription"] = latest["versionDescription"]
    cur.update({
        "version": latest["version"],
        "date": latest["date"],
        "downloadURL": latest["downloadURL"],
        "size": latest["size"],
        "localizedDescription": latest.get("versionDescription", ""),
    })
    if latest.get("buildVersion"):
        cur["buildVersion"] = latest["buildVersion"]
    if latest.get("minOSVersion"):
        cur["minOSVersion"] = latest["minOSVersion"]
    if latest.get("sha256"):
        cur["sha256"] = latest["sha256"]
    else:
        cur.pop("sha256", None)
    return True


def main():
    check_only = "--check-only" in sys.argv
    data = json.loads(SOURCE_PATH.read_text())
    by_name = {a["name"]: a for a in data["apps"]}
    changes = []
    for name, fetcher in FETCHERS.items():
        try:
            latest = fetcher()
        except Exception as e:
            print(f"SKIP {name}: {e}")
            continue
        app = by_name.get(name)
        if app is None:
            print(f"SKIP {name}: not in source.json")
            continue
        try:
            if apply_update(app, latest):
                changes.append(f"{name} -> {latest['version']}")
                print(f"UPDATE {name} -> {latest['version']} ({latest['date']})")
            else:
                print(f"OK {name} {latest['version']} (up to date)")
        except Exception as e:
            print(f"SKIP {name}: {e}")

    # Coda: re-add only when its release is back and the IPA is reachable.
    coda = None
    coda_error = None
    try:
        coda = fetch_coda()
    except Exception as e:
        coda_error = e
        print(f"SKIP Coda: {e}")
    if coda and "Coda" not in by_name:
        if head_ok(coda["downloadURL"]):
            app = dict(CODA_TEMPLATE)
            app.update({
                "version": coda["version"],
                "versionDate": coda["date"],
                "versionDescription": coda["versionDescription"],
                "downloadURL": coda["downloadURL"],
                "size": coda["size"],
                "versions": [{
                    "version": coda["version"],
                    "date": coda["date"],
                    "downloadURL": coda["downloadURL"],
                    "size": coda["size"],
                    "localizedDescription": coda["versionDescription"],
                    "minOSVersion": "16.0",
                }],
            })
            data["apps"].append(app)
            changes.append(f"Coda -> {coda['version']} (re-added)")
            print(f"UPDATE Coda -> {coda['version']} (re-added)")
        else:
            print("SKIP Coda: IPA URL not reachable")
    elif coda:
        print(f"OK Coda {coda['version']} (already in source, not auto-updated)")
    elif coda_error:
        print("SKIP Coda: upstream check failed, not re-adding")
    else:
        print("SKIP Coda: no GitHub release yet, not re-adding")

    if not changes:
        print("No changes.")
        return 0
    print("Changes:", ", ".join(changes))
    if check_only:
        return 0
    # Final validation: no null dates, all sizes are ints.
    for app in data["apps"]:
        assert app["versions"][0].get("date"), f"{app['name']}: null date"
        assert isinstance(app["versions"][0].get("size"), int), f"{app['name']}: bad size"
    SOURCE_PATH.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    print("Wrote source.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
