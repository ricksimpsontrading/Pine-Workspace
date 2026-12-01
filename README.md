# Pine Workspace

**A Claude Code workspace for people who write and maintain TradingView Pine Script v6 indicators, strategies and libraries.**

Pine Workspace (PWS) turns Claude Code into a careful assistant for your Pine projects. You ask for a change in plain language; PWS predicts what it may affect, tests it locally when that is useful, compares the result with the previous one, and keeps your decisions with their evidence. TradingView remains the final authority.

**Version 3.0.0** adds an assisted development environment at the terminal: impact predictions before a result, comparisons between results, recorded judgements and decisions, and experiments that run only after your confirmation.

[Download a release](https://github.com/ricksimpsontrading/Pine-Workspace/releases) · [Installation guide](INSTALL.md) · [Changelog](CHANGELOG.md) · [Licensing](docs/licensing/LICENSING.md)

## Get started in three steps

1. **Check the requirements:** macOS, Python 3.9+, Claude Code; Node.js and npm for local tests.
2. **Install:** download the release ZIP, verify it, then run `python3 install.py` from the extracted folder.
3. **Open your workspace:** run `claude` in the installation folder, then type `/pws`.

## What you can do

| You want to… | PWS helps you… |
|---|---|
| **Change an indicator** | predict which outputs may change, test the saved revision locally, and read what actually changed |
| **Continue an existing script** | import it with its existing licence and build the context Claude Code needs |
| **Start a new script** | define the purpose, research the approach and plan the architecture before writing code |
| **Remember why** | record your decisions with the judgements and runs they rest on, and find them again later |
| **Compare two versions of an idea** | prepare a declared experiment, confirm its computations, then reread its archive without computing |
| **Publish** | prepare documentation, licence texts, TradingView checks and a GitHub export that you authorize explicitly |

## Requirements

| Component | Requirement |
|---|---|
| **macOS** | The verified platform. Linux has not been verified; Windows is not supported yet. |
| **Python 3.9 or later** | The installer and the workspace tooling (standard library only). |
| **Claude Code** | The guided workflows run inside Claude Code. |
| **Node.js and npm** | For local tests and the browser chart. The installer prepares them when Node.js, npm and a network connection are available; without them, everything else works. |
| **Git** | Recommended for local history; required for GitHub exports. |

## Install

1. From the [Releases page](https://github.com/ricksimpsontrading/Pine-Workspace/releases), download `pine-workspace-3.0.0.zip` and `pine-workspace-3.0.0.zip.sha256` into the same folder, then check the download:

   ```bash
   shasum -a 256 -c pine-workspace-3.0.0.zip.sha256
   ```

   It should print `OK`. This checks integrity only; the release is not signed.

2. Extract the ZIP, open Terminal in the extracted folder, and run:

   ```bash
   python3 install.py
   ```

   Choose an installation folder (a new one, not the extracted folder), English or French, and the copyright holder for your own scripts. The installer then prepares the local test components: PineTS, Vela and the demonstration data, from the shipped lockfiles and inside the installation folder. If a component cannot be prepared, it tells you how to resume. [Installation guide](INSTALL.md).

3. Open your workspace:

   ```bash
   cd "/path/to/your/pine-workspace"
   python3 -m tools.pws_workspace doctor
   claude
   ```

   Then, inside Claude Code, type `/pws`. It is a Claude Code command, not a shell command.

### Update from 2.3.0

Never reinstall over an existing workspace. In Claude Code, open **`/pws` → Maintenance / configuration → Tools and updates → Update Pine-Workspace**. PWS searches the official releases, or uses a package you already downloaded, then shows the changes, a verified plan and one confirmation. After that, it applies the update and the migrations, then checks the result.

With a downloaded package, the same steps are available as commands, run from your installation folder:

```bash
python3 -m tools.pws_workspace update guide --stage prepare --package /path/to/pine-workspace-3.0.0.zip
python3 -m tools.pws_workspace update guide --stage apply --plan-file <plan given by the previous step> --yes
```

Your scripts, settings, sessions, runs, judgements, decisions and archives are kept. The only migration records the new version number. A backup is made first, and the [migration and rollback guide](docs/architecture/MIGRATION.md) explains how to go back.

## Quick start: change an indicator and see what changed

Suppose you have a script `My RSI` (a fictitious example):

```pine
//@version=6
indicator("My RSI")
plot(ta.rsi(close, 14), title="RSI")
hline(70, "Upper")
hline(30, "Lower")
```

1. Type `/pws`, then choose **Development → Develop / fix** and your script.
2. Ask in plain language: *"Change the RSI length from 14 to 21 and tell me what changes."*
3. Claude Code classifies the change and, when a local test is useful, proposes one. You choose the data, for example the demonstration data (500 simulated candles). From then on, each save of the work copy is computed once by PineTS on your machine.
4. **Before reading the result**, PWS predicts the impact of the edit:
   - `RSI` may change, because it depends on the edited length;
   - `Upper` and `Lower` stay identical, because they are constants.
5. **After the computation**, PWS compares the new result with the previous one and suggests the next useful check:
   - from bar 14 to bar 20, only the 14-period version has a value;
   - from bar 21, the two defined values differ;
   - `Upper` and `Lower` are identical on every bar.
6. Claude Code records its judgement of each output (EXPECTED, UNEXPECTED or UNRESOLVED) with the runs it rests on. If you decide to keep the change, your decision can be recorded with that evidence. Later, **Development → Recall a decision or a judgement** finds it again, without computing anything.

"May change" never means "will change", and a local PineTS result is not a TradingView validation.

## The `/pws` menu

The menu asks for the action first, then the script, the experiment or the archive.

| Family | Main actions |
|---|---|
| **Development** | Develop / fix · Recall a decision or a judgement · Documentation / tutorial · New script · Import a script |
| **Research / laboratory** | Documentary research · Prepare an experiment · Read an archived experiment |
| **Quality / publication** | Local test (PineTS) · TradingView validation · Review · Deep audit · Licence and terms of use · Prepare a publication · GitHub export |
| **Maintenance / configuration** | Workspace diagnostic · Detailed state · Configuration · Tools and updates · Archives and cleanup |

### Assistance profiles

Choose how much Claude Code explains in **Maintenance / configuration → Configuration**:

| Profile | What it changes |
|---|---|
| **Essential** | short answers: the fact, the result, the next useful check |
| **Adaptive** (default) | explanations matched to the question |
| **Deep Engineering** | the full reasoning, the checks proposed and their cost |

A profile changes the presentation only. Budgets, confirmations, protections and verification levels stay the same.

## What the assisted development environment adds

| Capability | What you get |
|---|---|
| **Predict the impact** | For each output: may change, stays identical, or uncertain, with the chain of definitions behind it. PWS says when an output may only be drawn elsewhere (for example `offset`) and when the analysis does not follow something (for example `strategy.equity`). |
| **Compare results** | Each saved revision is compared with the previous good result: values present in one run only, first differences between defined values, objects or styles that changed without being announced. Runs that are not comparable are never compared. |
| **Keep decisions and their evidence** | Claude Code's judgement of each output, and your decisions, are recorded with the runs, bars and source lines they rest on. When you read them again, PWS checks that evidence again. |
| **Run experiments with confirmation** | A declared experiment (for example a variant of an EMA spread) stops at its plan, with its budget, until you confirm the computations. It can be resumed, and its archive is reread later without computing. |

## Local computation, chart and TradingView

- **PineTS** is the computation engine of local tests. It runs your exact source on local data, in a separate Node.js process. A PineTS result is an observation on your machine. It is not an authority on Pine semantics.
- **Vela** draws a result in your browser from the files of the same run, without a second computation, and can export a PNG. It is optional: the numeric result never depends on it.
- **TradingView** remains the authority for compilation and chart behaviour. PWS prepares the checks to perform there, in the default `manual` mode. A script is never called TradingView-validated without a real run on its exact source.

| Availability | Features |
|---|---|
| **Standard package** | `/pws` menu and workflows, standards, documentation, licence texts, TradingView check preparation, GitHub export, recall of decisions and judgements, reading of archived experiments, updates |
| **With the PineTS component** (Node.js and npm, prepared by the installer) | local tests, impact prediction and result comparison in a local test session, judgements on runs, experiments, `trace` and `replay` |
| **Optional component** | Vela browser chart and PNG export: shipped in the standard package and prepared by the installer, absent from the special numeric-only package |
| **Experimental** | automatic follow-up of a local test session, drawing of lines and fills on the chart (final state only), the `chrome-experimental` TradingView mode |

## Your workspace, your identity

- **Personal settings.** Your identity, language and preferences live in `pws.config.json`. That file stays out of version control and out of distributions.
- **Language.** English is the default interface language; French is available.
- **Ownership.** Your scripts use your identity. PWS never inserts its author's identity as their owner.
- **Licences.** Each project has a profile: FREE, PRIVATE or COMMERCIAL. Existing licences are recorded, never silently replaced, and generated legal templates are in English.
- **Publication.** Commits, pushes and publications always wait for your explicit authorization. Nothing is published to GitHub or TradingView automatically.

## Useful commands

Run these from your installation folder:

```bash
python3 -m tools.pws_workspace doctor            # read-only diagnostic report
python3 -m tools.pws_workspace session-status    # compact workspace state
python3 -m tools.pws_workspace tooling-status    # PineTS and Vela state
python3 -m tools.pws_workspace version           # installed version
```

The diagnostic reports findings; it never repairs anything by itself.

## Licensing

| Component | Licence |
|---|---|
| **Pine Workspace core** | [Apache License 2.0](LICENSE) |
| **PineTS adapter** (`tools/pine_exec`) | [GNU AGPL v3 only](tools/pine_exec/LICENSE) |
| **PineTS, Vela and vela-ui**, installed by the installer from npm | their own licences (PineTS AGPL-3.0-only; Vela and vela-ui Apache-2.0, with an attribution requirement); see the [third-party notices](THIRD_PARTY_NOTICES.md) |
| **Reusable legal templates** | [Apache License 2.0](LICENSE), plus the [Template Permission](docs/licensing/TEMPLATE_PERMISSION.md) |

Your scripts have their own terms; see the [licence profiles](docs/licensing/PROFILES.md), the [licensing matrix](docs/licensing/LICENSING.md) and the [NOTICE](NOTICE). The legal scope of the boundary between the Apache-licensed core and the AGPL-licensed adapter is unresolved. The licence allocation and the technical tests are not legal clearance.

## Documentation

| Guide | Purpose |
|---|---|
| [Installation](INSTALL.md) | Requirements, setup, local test components, verification |
| [Operations](docs/architecture/OPERATIONS.md) | Detailed procedures, including the local test session |
| [Migration and rollback](docs/architecture/MIGRATION.md) | Updating an installation and going back |
| [Architecture](docs/architecture/ARCHITECTURE.md) | Workspace structure and design decisions |
| [Pine Script standard](standards/PINE_SCRIPT_V6_STANDARD.md) and its [index](standards/INDEX.md) | Development conventions |
| [Changelog](CHANGELOG.md) | What changed in each version and the limits that remain |

The reference documentation (`docs/`, `standards/`) is in English. The Claude Code instruction files (`CLAUDE.md` and `.claude/`) are mostly in French. Whatever the language of a file, Claude Code answers in the language you configured.

## Reporting an issue

Use [GitHub Issues](https://github.com/ricksimpsontrading/Pine-Workspace/issues). Include your Pine Workspace version, your operating system, the steps to reproduce and the error message. Before posting, remove credentials, personal paths, private source code and other sensitive information.
