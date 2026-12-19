# Commitr

![License](https://img.shields.io/badge/license-MIT-green) ![Python](https://img.shields.io/badge/python-3.8%2B-blue) ![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows-lightgrey)

> Writes a conventional-commit message from your staged diff.

Commitr reads `git diff --cached`, works out the commit type and scope from the changed paths and the diff content, and prints a short imperative subject with a bullet body. It uses fixed rules. It makes no network calls and uses no AI API, so the same diff always gives the same message.

## Overview

Run it after `git add`. It prints a message like `feat(auth): add login` followed by one bullet per changed file. You can print it, copy it, or let Commitr run `git commit -F` after you confirm. If the guess is wrong, override the type or scope with a flag.

## Features

- Infers the type: `feat`, `fix`, `docs`, `test`, `chore`, `refactor`, `style`, `ci`, `build`
- Infers the scope from the changed paths (skips generic folders like `src` and `lib`)
- Spots new functions and classes in the diff and names them in the subject and body
- Detects whitespace-only changes (`style`), renames and deletions
- Keeps the subject under 72 characters
- `--print` (default) only prints the message
- `--commit` shows the message, asks `y/N`, then runs `git commit -F` with it
- `--type` and `--scope` override the guess
- `--diff-file` reads a saved diff, so you can try it without a repository
- Python standard library only

## Usage

```bash
git add src/auth/login.py
python3 commitr.py                    # print the message
python3 commitr.py --commit           # show it, ask y/N, then commit
python3 commitr.py --type fix         # force the type
python3 commitr.py --scope api        # force the scope (use --scope "" for none)
python3 commitr.py --repo ~/code/app  # read another repository
git diff --cached > change.diff
python3 commitr.py --diff-file change.diff
python3 commitr.py --version
```

Exit codes: `0` on success, `1` for an error (not a repository, nothing staged, git missing) or when you answer anything but `y` or `yes` at the `--commit` prompt, `2` for a bad option, `130` when you press Ctrl-C. With `--commit`, a failed `git commit` (for example a pre-commit hook) returns git's exit code. Commitr commits whatever is staged, so check `git status` first. It works on a repository with no commits yet and on a detached HEAD.

Example output:

```
feat(auth): add login

- add src/auth/login.py (+12)
  - adds login, logout
```

How it decides the type:

| Changed files | Type |
| --- | --- |
| `.github/workflows/*`, `.gitlab-ci.yml` | `ci` |
| `package.json`, lockfiles, `Dockerfile`, `Cargo.toml` | `build` |
| `tests/`, `test_*.py`, `*.test.ts` | `test` |
| `README.md`, `docs/`, `*.md` | `docs` |
| `.gitignore`, config files | `chore` |
| source file, new file or new function | `feat` |
| source file, fix-like words (`null`, `crash`, `typo`, `retry`) | `fix` |
| source file, similar lines added and removed | `refactor` |
| source file, only whitespace changed | `style` |

When source files are mixed with docs or tests, the source change decides the type.

Run the tests (the integration tests build throwaway git repositories in a temp folder with an isolated git config):

```bash
python3 -m unittest discover -s tests
```

## Requirements

- Python 3.8 or newer
- Git

## Tech Stack

- Python 3 (standard library only)
- `unittest` for tests

## License

MIT © 2026 Sudarshan Kishor Chaudhari (SudarshanTechLabs) — see [LICENSE](LICENSE).

---

## About

I'm Sudarshan Kishor Chaudhari, a Senior Quality Engineer, Test Automation specialist, and AI systems builder based in Bangkok, Thailand.

I have 13+ years of experience in software quality engineering, working across SaaS, fintech, gaming, web, mobile, cloud, and digital signage platforms. My background combines hands-on test automation with QA leadership, test strategy, CI/CD, release quality, production investigation, and cross-platform validation.

Alongside my professional QA career, I run [SudarshanTechLabs](https://sudarshantechlabs.com/), my independent engineering and product lab where I design, build, test, and ship software across Android, web, AI, cybersecurity, developer tooling, and cross-platform applications.

### What I work on

- ⚙️ **Quality Engineering & Test Automation** — Playwright, Selenium, Cypress, Appium, API testing, automation frameworks, end-to-end testing, CI/CD, release gates, GitHub Actions, risk-based testing, and production validation
- 🤖 **AI Systems & Automation** — AI agents, multi-agent orchestration, MCP servers, AI-assisted QA, prompt tooling, developer workflows, automation systems, and Claude Code plugins
- 📱 **Mobile & Cross-Platform Applications** — Android applications built with Kotlin and Jetpack Compose, Google Play releases, automated build and publishing pipelines, and cross-platform development spanning iOS, web, Windows, and macOS
- 🌐 **Web Applications & Platforms** — Full-stack applications using Next.js, TypeScript, Firebase, Cloudflare, REST APIs, and modern web infrastructure
- 🛠️ **Developer Tooling & CLI Engineering** — Rust, Python, TypeScript, CLI utilities, multi-repository tooling, build automation, release tooling, and engineering productivity systems
- 🛡️ **Cybersecurity & Observability** — Threat detection, log analysis, security auditing, vulnerability assessment, monitoring, and security-focused developer tools
- 📺 **Digital Signage & Device Platforms** — Content validation, playback testing, device compatibility, production investigation, monitoring, and QA across diverse hardware and operating-system environments

My work sits at the intersection of quality engineering, automation, AI, and software development. I approach products with a QA mindset from the beginning: understanding failure modes, designing for testability, automating repetitive work, and building release confidence into the engineering process.

Through SudarshanTechLabs, I also build products and tools from idea to production, covering architecture, development, testing, CI/CD, release automation, monitoring, and ongoing maintenance.

🌐 [sudarshantechlabs.com](https://sudarshantechlabs.com/) · 💼 [LinkedIn](https://linkedin.com/in/sudarshan-chaudhari) · 🐙 [GitHub](https://github.com/SUDARSHANCHAUDHARI) · ✉️ [sunny.sudarshan@gmail.com](mailto:sunny.sudarshan@gmail.com)
