# Git commands for Data Engineering Copilot

Use PowerShell in VS Code. This checkout already tracks `origin/main` on [GitHub](https://github.com/Rishikesh287/Data-Engineering-Copilot). Skip repository initialization and branch resets.

## Commit and push this guide

Run these commands from the repository root. Git tracks the README as lowercase `readme.md`.

```powershell
Set-Location 'D:\GitHub\Data-Engineering-Copilot'
git status -sb
git add -- docs/GIT_COMMANDS.md readme.md
git diff --cached --stat
git diff --cached
```

Press **Q** if Git opens a scrolling viewer. Review all staged changes, including anything staged earlier. Keep credentials, local configuration, uploads and generated reports private. The tracked `.env.example` should contain placeholders only.

```powershell
git commit -m "Document Git commands for the DEC workflow"
git push origin main
git status -sb
```

The `-m` option supplies the message directly, so Git skips the commit editor. A commit saves a local snapshot. A push sends committed changes to GitHub.

## Everyday workflow

Before editing, check that the working tree is clean and bring your branch up to date.

```powershell
git status
git pull --ff-only
```

After editing, inspect your changes. Stage individual paths as shown above, or use `git add -A` if you intend to include every nonignored addition, edit and deletion.

```powershell
git status --short
git diff
git add -A
git diff --cached --name-status
git diff --cached --check
git diff --cached
```

After review, enter a message describing the actual change.

```powershell
$message = Read-Host 'Commit message'
git commit -m "$message"
```

If the commit succeeds, publish and verify it.

```powershell
git push
git fetch origin
git status -sb
git log -1 --oneline
git log --oneline origin/main..HEAD
```

On `main`, the last command should print nothing when GitHub has all your local commits. A status line of `## main...origin/main` with no additional paths means the branches match and the working tree is clean.

## Working on a separate branch

Start from an up-to-date `main`. Replace the example branch name with one for your task.

```powershell
git switch main
git pull --ff-only
git switch -c feature/update-guardrails
```

Stage and commit your work, then run the first push for this branch.

```powershell
git push -u origin feature/update-guardrails
```

Open a pull request on GitHub. After it merges, switch back to `main` and run `git pull --ff-only`.

## Troubleshooting

| Situation | What to do |
| --- | --- |
| VS Code opens `COMMIT_EDITMSG` | Type a message on the first line, save and close the tab. To cancel a normal commit, remove all non-comment lines, save and close. |
| A file was staged accidentally | Run `git restore --staged -- path/to/file` to keep the local edits and remove the file from the next commit. |
| A file shows `AM` or `MM` | The working copy changed after staging. Review `git diff` and stage the file again to include the latest edits. |
| Git says nothing to commit | Check `git status -sb`. If the branch is ahead, run `git push`. |
| Push rejected because the remote advanced | Run `git fetch origin` and `git log --oneline --left-right HEAD...origin/main`. If only behind, run `git pull --ff-only`. If both sides have commits, review and merge the histories before pushing. Avoid force-pushing shared branches. |
| Unsure where changes will go | Run `git remote get-url --push origin` and `git branch -vv`. Confirm the destination is `Rishikesh287/Data-Engineering-Copilot`. |

For setup, startup and testing, see the [application command guide](RUN_COMMANDS.md).
