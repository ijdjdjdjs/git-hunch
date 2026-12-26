# git-hunch

**What did I forget to change?** Run `git hunch` before committing. It checks your staged paths against local Git history and suggests up to three files worth a second look.

![A real run on GitHub CLI. Its pull request creation code changed alongside its test in 24 of 37 commits.](docs/example.png)

In [GitHub CLI](https://github.com/cli/cli/tree/0c8853fe5d5b5ec65e967daaf026b1f8ea130771), changing `pr create` also points to `issue create`. You can inspect the shared commits with `git show --stat 4f2cfe92e349`.

One Python file. No model, API key, server or third-party runtime packages. No hooks to install.

## Try it on your own history

Download and unzip this repository. From its directory, run these commands with **Python 3.9+** and **Git 2.31+**. Point them at an existing project with some commit history.

```sh
python hunch.py -C /path/to/project --backtest
python hunch.py -C /path/to/project
```

The first command works on a clean checkout. The second checks the staging area. To use it as a Git subcommand, run `python -m pip install .` from the git-hunch directory with your Python scripts directory on PATH. Then, inside any project:

```sh
git hunch                          # Review staged changes
git hunch --file src/api.py        # Explore a path without editing anything
git hunch --base origin/main       # Review the commits on this branch
git hunch --backtest               # Measure how well it works here
git hunch --json                   # Get the staged report as JSON
```

- **Staged** checks the index. An `[unstaged]` tag means the suggested file already has working-tree changes. Nothing is staged or edited for you.
- **File** accepts repeatable, repository-relative paths in HEAD. Use forward slashes.
- **Base** compares the merge base to HEAD and learns only from history through that merge base. Local edits are excluded.
- **JSON** works with every mode. A successful check exits with 0, including when there are suggestions. Errors exit with 2.

## Can it find a missing file?

We hid one modified file in each of **687** historical changes. Git-hunch found it in **332** cases. Always guessing the three most frequently changed files found it in **161**.

| Repository at tested revision | Trials | git-hunch hits | Frequent-file hits | Trials with hints |
| --- | ---: | ---: | ---: | ---: |
| [GitHub CLI](https://github.com/cli/cli/commit/0c8853fe5d5b5ec65e967daaf026b1f8ea130771) | 231 | 149 (64.5%) | 79 (34.2%) | 191 |
| [Flask](https://github.com/pallets/flask/commit/49943b5a94413a530761350f04e896f76e8d620e) | 193 | 91 (47.2%) | 34 (17.6%) | 175 |
| [Requests](https://github.com/psf/requests/commit/76dfda3dbbe33933fa68700320ad889a3b97aa6a) | 133 | 49 (36.8%) | 16 (12.0%) | 87 |
| [ripgrep](https://github.com/BurntSushi/ripgrep/commit/496a9db8afade4e21334133af92fabff15f7cf4e) | 130 | 43 (33.1%) | 32 (24.6%) | 95 |

These are simulated omissions. They measure recovery of a known change. They cannot tell you how often a real suggestion is necessary.

<details>
<summary>Reproduce the benchmark</summary>

In a disposable clone of each project, check out the linked revision and run `git hunch --backtest`. For example, after installing:

```sh
git clone https://github.com/cli/cli.git
cd cli
git checkout --detach 0c8853fe5d5b5ec65e967daaf026b1f8ea130771
git hunch --backtest
git hunch --file pkg/cmd/pr/create/create.go
```

The tool walks up to 1,500 first-parent commits oldest first. It tests the last 300 or half the available history, whichever is smaller. Each trial needs 2–30 paths and at least one modified file. The first eight hex digits of the commit ID modulo the number of sorted modified paths select the hidden file.

Both methods use only earlier commits and exclude visible paths from their guesses. A target never seen before is still scored. Empty suggestion lists count as misses. The current change enters training only after the trial.

</details>

## Why did it suggest that file?

A file qualifies if it changed alongside a selected path at least three times, in at least 25% of that path’s commits, and at least 1.4 times as often as its background rate. For each candidate, the strongest qualifying pair wins.

```text
score = (pair rate − background rate) × source commits / (source commits + 4)
```

This discounts small samples and files like changelogs that are edited everywhere. The report shows the underlying counts and up to three recent commit IDs.

Root commits, empty commits and changes spanning over 30 paths do not contribute to counts. Merges are compared to their first parent. Renames start a new path. Short histories, squashed changes and unrelated edits bundled together can produce weak or misleading results. Review the evidence before acting on a hint.

Git-hunch reads paths and commit metadata through local Git commands. Reports can include private filenames and commit IDs. Review them before sharing.

## Development

Run `python -m unittest -v` from this directory. The tests create temporary Git repositories.

[MIT license](LICENSE)
