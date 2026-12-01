# Installing Pine Workspace

Pine Workspace (PWS) is a Claude Code workspace for developing, maintaining, documenting,
validating and preparing the publication of Pine Script V6 scripts. This document covers a
**new installation** from a downloaded distribution package. An existing installation is
upgraded with the migration procedure (`docs/architecture/MIGRATION.md`), never by reinstalling
over it.

## Requirements

| Component | Required | Notes |
|---|---|---|
| macOS | yes (first supported platform) | Windows: deferred in this version. Linux: not verified. |
| Python 3.9 or later (standard library only) | yes | the deterministic tooling and the installer |
| Claude Code | yes | the assistant harness (skills, rules, agents, hooks) |
| Git | recommended | local history and worktrees; without it PWS runs in a documented degraded mode |
| Node.js + npm | for local tests and charts | the installer prepares PineTS and Vela with them; without them PWS installs and works, local tests and charts wait until Node.js is installed (section 5) |

## 1. Check the downloaded archive

A release is published with the archive `pine-workspace-<version>.zip` and its SHA-256 in
`pine-workspace-<version>.zip.sha256`. Check it before extracting (integrity of the download;
not a proof of authenticity — no signature is published):

```bash
shasum -a 256 -c pine-workspace-<version>.zip.sha256
```

## 2. Choose the installation folder

The **downloaded package folder** (where `install.py` lives, the extracted archive) is not the
installation folder. The installer proposes a default target (`~/pine-workspace`), lets you
change it, accepts paths with spaces (typed, quoted or dropped into the Terminal), checks that
the folder is writable, detects an existing installation and never overwrites a non-empty
folder. The chosen path is recorded in `~/.config/pine-workspace/install.json` (or
`$XDG_CONFIG_HOME/pine-workspace/install.json` when `XDG_CONFIG_HOME` is set) and proposed again on
later runs. `--no-record` installs without writing that file (a trial installation, for example).
When the file already points to another existing installation, it is kept as it is and the
installer says so; `--replace-record` points it to the new installation instead.

What gets installed: **exactly the files listed by the package's core manifest**
(`PWS_DISTRIBUTION.json`), each one checked against its SHA-256 before anything is written —
an incomplete or altered package installs nothing. Nothing else found beside the package is
ever copied: no Git history or remote (a clone of the public repository gets a fresh local
repository), no configuration, no products. `install.py` is part of the core manifest (compared
by `upgrade`), but it only runs from a downloaded package folder: it refuses to run from an
installation. The files are prepared in a hidden folder next to the target and renamed into
place once configured, so an interruption never leaves a half-installed target.

```bash
cd "/path/to/the/extracted/package"
python3 install.py                       # interactive: folder, language, copyright holder
python3 install.py --target "~/My Pine Workspace" --language en --yes   # non-interactive (--yes required)
```

At the end, the installer prepares the **local test components** by itself (section 5): there is
no option to choose and no npm command to type.

## 3. First configuration

The installer runs the first configuration (`python3 -m tools.pws_workspace init`):

- **language** of the conversation and of the menus (menus, explanations, questions, confirmations,
  reports): `en` (default) or `fr` — changeable
  later with `config set language fr`;
- **identity**: the copyright holder of **your** scripts (`identity.copyright_holder`). It is
  used by the licence header templates and by the header checks. Leave it empty to set it
  later (`config set identity.copyright_holder "Your Name"`); until then copyright checks are
  reported UNVERIFIABLE, never as violations;
- **TradingView validation mode**: `manual` by default; `chrome-experimental` stays an explicit
  option you enable yourself (`tv-mode chrome-experimental`).

Everything personal lives in `pws.config.json` at the workspace root (not versioned, never part
of a distribution). Claude Code's own settings (`.claude/settings*.json`) hold permissions only.

## 4. Verify

```bash
cd "<installation folder>"
python3 -m tools.pws_workspace doctor
python3 -m unittest discover -s tools/tests -t .
```

The doctor is read-only: it reports, it never repairs automatically.

Known limitation of this step (A-09, deferred): the tests that build a distribution from your
installation run the same privacy check as a real build. If the copyright holder you configured
appears word for word in a shipped file (for example a name used by a test fixture), those
tests fail because the check refuses the build; it is the privacy check working, not a defect of
your installation. Tests that need Node.js and PineTS are reported as skipped until the components
are prepared (section 5). Never weaken the check to make the suite pass.

## 5. Local test components (prepared by the installer)

The installer runs `python3 -m tools.pws_workspace components prepare` in the new installation:

- **PineTS** (the only computation engine, `tools/pine_exec`) and **Vela** (the browser chart that
  displays the results computed by PWS, `tools/vela_view`) are installed with
  `npm ci --ignore-scripts` from the shipped lockfiles, at their exact pinned versions, inside the
  installation folder only — nothing is installed globally; npm's cache and logs go to
  `.claude/runtime/npm-cache` of the installation, not to `~/.npm`;
- PineTS is verified (pin, lockfile, registry integrity, installed artefact, executor fingerprint);
- Vela's provenance is established from its verified npm archive (pinned version only — never an update);
- the 500-candle demonstration dataset is generated (deterministic, checked by SHA-256);
- no follow-up is started and no browser is opened.

If Node.js/npm is missing, or a step fails (network, disk…), the installation itself is kept and
usable; the installer says what is ready, what is missing, and exits with code 4. Resume at any
time, from the installation folder (your scripts and settings are kept):

```bash
python3 -m tools.pws_workspace components prepare --text
```

A Vela failure leaves the numeric local test usable when PineTS is ready. `components status`
shows the last preparation. PWS never updates PineTS or Vela silently: the guided paths
(`/pws → Maintenance / configuration → Tools and updates → PineTS` or `Vela`) search, show a plan
and apply only after one confirmation, with a verified rollback point. PineTS is a local
laboratory; TradingView remains the validation authority.

**First chart**: `claude`, then `/pws → Quality / publication → Local test (PineTS)`, choose your
script and the demonstration data; then "Open the chart".

## 6. Start

```bash
claude            # the PWS state is shown at session start
/pws              # guided menu
```

## Licences

- Pine Workspace's own components: Apache License 2.0 for the core (`LICENSE`) and GNU AGPL v3 only
  for the PineTS thin adapter (`tools/pine_exec/LICENSE`) — see `NOTICE` and
  `docs/licensing/LICENSING.md`. PineTS and Vela are not shipped in the archive: the installer
  installs them with npm into your installation, each under its own licence (PineTS AGPL-3.0-only,
  Vela and vela-ui Apache-2.0 — `THIRD_PARTY_NOTICES.md`).
- Your scripts: **yours**. PWS never imposes its licence or its authors' identity on them; you
  choose a profile per project (FREE / PRIVATE / COMMERCIAL — see `docs/licensing/PROFILES.md`).
- Licence templates rendered for your scripts (headers, notices, grants, EULAs): reusable and
  modifiable in your product documents without PWS attribution, under the Template Permission
  (`docs/licensing/TEMPLATE_PERMISSION.md`).
- Third-party components: their own licences (`THIRD_PARTY_NOTICES.md`).

## Upgrading an existing installation

Never reinstall over an existing installation (`install.py` refuses it). Guided path, in Claude Code:
`/pws → Maintenance / configuration → Tools and updates → Update Pine-Workspace` (with French menus:
`… → Outils et mises à jour → Mettre à jour Pine-Workspace`) — an
explicit search of the official releases (or a local package you already downloaded), the changes
and limits of the new version, a plan, one grouped confirmation, then `upgrade` and `migrate` run
for you, followed by a verification. Nothing is searched at session start and nothing is applied
automatically; the same steps exist as commands (`update check`, `update fetch` or
`update prepare --package <zip>`, `update plan --package-dir …`, `update apply --plan-file … --yes`).
Manual commands, equivalent, from the installed workspace:

```bash
cd "<installation folder>"
python3 -m tools.pws_workspace upgrade --from "/path/to/new/package" --plan     # preview: add / update / remove / keep-local / conflict
python3 -m tools.pws_workspace upgrade --from "/path/to/new/package" --apply    # backup first; refuses locally modified core files unless --overwrite-local
python3 -m tools.pws_workspace migrate --plan && python3 -m tools.pws_workspace migrate --apply   # data migrations, separately
python3 -m tools.pws_workspace doctor
```

Your scripts, evidence, archives, `pws.config.json` and Claude Code approvals are never touched.
Rollback: `migrate --rollback <stamp>` (data) then `upgrade --rollback <stamp>` (code). Details:
`docs/architecture/MIGRATION.md`.

## Uninstall

Delete the installation folder and, if you wish, the record file
`~/.config/pine-workspace/install.json` (or `$XDG_CONFIG_HOME/pine-workspace/install.json`; none with
`--no-record`). The installation itself (including the preparation of its components) writes
nothing else outside the installation folder, except temporary folders of the system (for example
the npm archives downloaded to establish Vela's provenance). Later, a guided update of PineTS runs
npm with its default cache (`~/.npm`), and third-party programs may keep their own files (for
example, macOS's Python may keep compiled files in its own cache).
