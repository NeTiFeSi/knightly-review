"""Make a new Anki base folder for one e2e run, with what a user would set up by hand. Test-only, NOT part of Knightly
Review. Run by `node e2e/run.mjs test` / `setup` (lib/desktop.mjs), with a Python that has Anki's `aqt` package.

    python3 make_profile.py --base DIR --profile NAME --port 8766 --addon knightly_review.ankiaddon

It uses Anki's own code for each step, the code behind its dialogs, without opening them:

- the profile: the profile manager, as the language dialog of a first start and "Add" in the profile window do;
- AnkiConnect: `download_and_install_addon`, what Tools > Add-ons > Get Add-ons runs for code 2055492159 (it
  downloads from AnkiWeb), then its config (the port) as the add-on's Config button saves it;
- Knightly Review: `AddonManager.install`, what "Install from file" runs for the .ankiaddon, then its config with
  the first-run dialog marked as done (no accounts: it fetches no games and runs no engine).

The folder gets a marker file, so the runner removes only folders it made. Refuses a folder that exists.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ANKICONNECT = 2055492159
MARKER = ".knightly-e2e"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--profile", required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--addon", default="", help="the Knightly Review .ankiaddon to install")
    ap.add_argument("--bare", action="store_true", help="only the profile, with no add-on")
    ap.add_argument(
        "--addon-only",
        action="store_true",
        help="the add-on and no AnkiConnect, its welcome window not opened (the long video)",
    )
    ap.add_argument("--welcome", action="store_true", help="leave the welcome window to open at the first start")
    args = ap.parse_args()

    base = Path(args.base).expanduser().resolve()
    if base.exists():
        print(f"{base} exists; refusing", file=sys.stderr)
        return 2
    addon = Path(args.addon or ".").resolve()
    if not args.bare and not addon.is_file():
        print(f"{addon} not found (python3 addon/build.py)", file=sys.stderr)
        return 2

    from anki.httpclient import HttpClient
    from aqt.addons import AddonManager, InstallOk, download_and_install_addon
    from aqt.profiles import ProfileManager

    base.mkdir(parents=True)
    (base / MARKER).write_text("Made by card/e2e/helper/make_profile.py; removed by the e2e runner.\n")

    pm = ProfileManager(base)
    pm.setupMeta()
    pm.setLang("en_US")  # what the first-start language dialog saves
    pm.create(args.profile)
    pm.db.close()

    addons = base / "addons21"
    addons.mkdir()
    if args.bare:
        print(json.dumps({"base": str(base), "profile": args.profile, "addons": []}))
        return 0
    mgr = AddonManager.__new__(AddonManager)  # without the main window: only its folder is used
    mgr.mw = SimpleNamespace(pm=SimpleNamespace(addonFolder=lambda: str(addons)))
    mgr.dirty = False

    if not args.addon_only:
        _id, result = download_and_install_addon(mgr, HttpClient(), ANKICONNECT)
        if not isinstance(result, InstallOk):
            print(f"AnkiConnect ({ANKICONNECT}) did not install: {result}", file=sys.stderr)
            return 1
        mgr.writeConfig(str(ANKICONNECT), {"webBindPort": args.port})

    result = mgr.install(str(addon))
    if not isinstance(result, InstallOk):
        print(f"{addon.name} did not install: {result}", file=sys.stderr)
        return 1
    package = json.loads((addons / "knightly_review" / "manifest.json").read_text())["package"]
    if not args.welcome or args.addon_only:
        mgr.writeConfig(package, {"setup_done": True})

    print(json.dumps({"base": str(base), "profile": args.profile, "addons": sorted(p.name for p in addons.iterdir())}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
