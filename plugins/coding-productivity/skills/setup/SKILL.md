---
name: coding-productivity:setup
description: 'Configure coding-productivity for your project. Auto-detects CLI tokens, keeps them in the settings file, 1Password or the macOS keychain, selects repos, and writes .coding-productivity.env.'
---

# coding-productivity Setup

## Interaction Method

Ask the user each question below using the platform's blocking question tool (e.g., `AskUserQuestion` in Claude Code, `request_user_input` in Codex). If no structured question tool is available, present each question as a numbered list and wait for a reply before proceeding. Never skip or auto-configure.

## Step 1: Check Existing Config

Read `.coding-productivity.env` in the current directory. If it exists, display current settings (mask tokens: show only last 4 chars; an `op://` value is a 1Password reference, show it whole; an empty token line on macOS means the keychain, so check with `token_store.py check`) and ask:

```
Settings file already exists. What would you like to do?

1. Reconfigure - Run setup again from scratch
2. Modify a section - Change repos, storage, scoring, etc.
3. View current - Show the file contents, then stop
4. Cancel - Keep current settings
```

If "View current": read and display the file (mask tokens), then stop.
If "Cancel": stop.
If "Modify a section": jump to Re-run Flow below.

## Step 2: Detect Platform and Token

Find the plugin scripts directory, used as `{scripts_dir}` below:

```bash
find ~/.claude/plugins -path '*/coding-productivity/scripts/detect_token.py' 2>/dev/null | head -1 | xargs dirname
```

Auto-detect an existing token (keychain, CLI, environment) without printing it:

```bash
python3 {scripts_dir}/detect_token.py github >/dev/null && echo "PLATFORM=github" || { python3 {scripts_dir}/detect_token.py gitlab >/dev/null && echo "PLATFORM=gitlab"; } || echo "NONE"
```

For a self-hosted GitLab, add `--url {gitlab_url}` to every `detect_token.py` and `token_store.py` call.

**If a token is detected**, ask:

```
Found existing CLI authentication ({platform}). How would you like to proceed?

1. Use detected token (Recommended) - No manual setup needed
2. Use a different platform or token - I'll provide one manually
```

If option 1: keep the detected platform, ask **Where to keep the token** below, then skip to Step 3.

**If no token detected**, or user chose option 2, ask:

```
Which Git platform do you use?

1. GitHub
2. GitLab
```

If GitLab, also ask for GitLab URL (for self-hosted instances).

Ask **Where to keep the token** below, then get it:

- **Keychain**: ask the user to run this in their own terminal. It prompts for the token without showing it, so it stays out of the conversation:
  ```bash
  python3 {scripts_dir}/token_store.py store gitlab --url {gitlab_url}   # or: store github
  ```
- **1Password**: ask for the reference, as described below.
- **Settings file**: ask the user to paste the token. Step 5 writes it in the file.

Validate the token by running via Bash. In place of `TOKEN`, use `$(python3 {scripts_dir}/token_store.py get ...)` for a keychain token, `$(op read "op://vault/item/field")` for one in 1Password (with `--account` if set), `$(python3 {scripts_dir}/detect_token.py ...)` for a detected one, or the pasted token:

- **GitHub**: `curl -s -o /dev/null -w "%{http_code}" -H "Authorization: Bearer TOKEN" https://api.github.com/user/repos?per_page=1`
- **GitLab**: `curl -s -o /dev/null -w "%{http_code}" -H "PRIVATE-TOKEN: TOKEN" GITLAB_URL/api/v4/projects?membership=true&per_page=1`

A `200` means valid. On failure, explain:
- **GitHub**: needs `repo` scope. Create at: https://github.com/settings/tokens
- **GitLab**: needs `read_api` scope.

Retry until validation succeeds.

### Where to keep the token

Ask, leaving out the keychain when not on macOS:

```
Where should the access token be kept?

1. macOS keychain (Recommended on a Mac) - Not stored as plain text
2. 1Password - The settings file holds a reference, not the token
3. Settings file - In .coding-productivity.env, readable only by you
```

- **Keychain**: leave `GITHUB_TOKEN` / `GITLAB_TOKEN` empty in the settings file. For a detected token, run `python3 {scripts_dir}/detect_token.py github | python3 {scripts_dir}/token_store.py store github` (for GitLab, `gitlab --url {gitlab_url}` in both commands). If saving fails, say so and offer the settings file.
- **1Password**: needs the `op` command-line tool (check with `op --version`). The token must already be in a 1Password item: ask the user to save it there, never create the item yourself. Ask for the reference (in the 1Password app, the menu next to the field has "Copy Secret Reference") and write it as the token, in quotes: `GITLAB_TOKEN="op://vault/item/field"`. If `op account list` shows more than one account, ask which and write its address in `OP_ACCOUNT`. Tell the user: 1Password asks for approval when an extraction starts, so a scheduled run with nobody present needs a service account (`OP_SERVICE_ACCOUNT_TOKEN` in its environment), which cannot read Personal, Private or Employee vaults.
- **Settings file**: a detected token is added after the file is written, in Step 5.

A token or reference in the settings file wins over the keychain. To move an existing setup to the keychain, store the token, then empty its line.

## Step 3: Repository Selection

Fetch the full list of accessible repositories using the validated token (in place of `TOKEN`, the same command substitution as in Step 2; never print it):

- **GitHub**: `curl -s -H "Authorization: Bearer TOKEN" "https://api.github.com/user/repos?per_page=100&type=all"` — extract `full_name`
- **GitLab**: `curl -s -H "PRIVATE-TOKEN: TOKEN" "GITLAB_URL/api/v4/projects?membership=true&per_page=100"` — extract `path_with_namespace`

Paginate if needed (follow Link headers).

Present as a multi-select:

```
Which repositories should be tracked? (comma-separated numbers, or "all")

0. Select all
1. org/repo-one
2. org/repo-two
...
```

## Step 4: Configure Options

Ask three quick questions:

**a. Storage:**

```
Storage backend?

1. DuckDB (Recommended) - Local file, zero cloud setup
2. BigQuery - Requires GCP project and service account
```

If BigQuery: ask for GCP Project ID, Dataset name, path to service account JSON.

**b. Anonymization:**

```
Anonymize developer identities?

1. Yes (Recommended) - Emails are hashed, real names stored separately
2. No - Emails stored as-is
```

If Yes: generate a key via Bash: `python3 -c "import secrets; print(secrets.token_hex(32))"`

**c. AI Scoring:**

```
Enable AI commit scoring? (uses Anthropic API, costs ~$0.001/commit)

1. No (default) - Raw metrics only
2. Yes - Score each commit's intellectual value with Claude Haiku
```

If Yes: ask for Anthropic API key, validate with curl. Then ask for the scoring model:

```
Which model should score commits?

1. claude-haiku-5-5 (Recommended) - Default. Low cost, medium effort
2. Another model ID - I'll provide one
```

Explain in one line: the scoring model is a measuring instrument. It is fixed in the config, never auto-selected, and changing it later means rescoring everything (`/coding-productivity:calibrate`, then `/coding-productivity:rebase`).

Write `SCORING_EFFORT=medium` and `SCORING_MAX_TOKENS=16000` unless the user asks for other values (effort: low, medium, high, xhigh or max; ignored by `claude-haiku-4*` models, which take neither adaptive thinking nor effort).

## Step 5: Write Config and Confirm

Write `.coding-productivity.env` using the Write tool:

```
# coding-productivity configuration
# Created by /coding-productivity:setup
# NEVER commit this file to version control.

PLATFORM={platform}
GITHUB_TOKEN={github_token}
GITLAB_TOKEN={gitlab_token}
OP_ACCOUNT={onepassword_account_or_empty}
GITLAB_URL={gitlab_url}
GITLAB_CA_BUNDLE=

REPOS={repos_comma_separated}

STORAGE_BACKEND={storage_backend}
STORAGE_MODE=readwrite
DB_PATH=.coding-productivity/data.duckdb
GCP_PROJECT_ID={gcp_project_id}
BQ_DATASET={bq_dataset}
GOOGLE_APPLICATION_CREDENTIALS={google_creds_path}

SCORING_ENABLED={true_or_false}
ANTHROPIC_API_KEY={anthropic_key}
SCORING_MODEL={scoring_model_or_empty}
SCORING_EFFORT=medium
SCORING_MAX_TOKENS=16000

ANONYMIZATION_ENABLED={true_or_false}
PSEUDONYMIZATION_KEY={key_or_empty}
PSEUDONYMIZATION_KEY_FORMAT=text

EXCLUDED_DEVELOPERS=
BOT_OVERRIDES=
IDENTITY_MERGES=
IDENTITY_AUTO_MERGE=true
IDENTITY_NO_MERGE=
DATE_FIELD=committed_date
MIN_ACTIVE_COMMITS=1
```

Leave keys blank when not applicable, and leave the token blank when it is in the keychain. `DATE_FIELD` is `committed_date` (the date a commit reached the branch) unless the user wants to reproduce older figures, in which case write `authored_date`. Then run via Bash:

```bash
chmod 600 .coding-productivity.env
```

If a detected token goes in the settings file, leave its line empty above and fill it with this, which does not print it:

```bash
python3 {scripts_dir}/detect_token.py github | python3 {scripts_dir}/token_store.py store github --env-file .coding-productivity.env
```

(For GitLab, `gitlab --url {gitlab_url}` in both commands.)

Add to `.gitignore` (create if needed):
```
.coding-productivity.env
.coding-productivity/
developer_mapping.json
```

Display summary (mask tokens) and warnings:

```
Saved to .coding-productivity.env

Platform:       {platform}
Token:          ****{last4}  [validated, in {keychain, 1Password or settings file}]
Repositories:   {count} selected
Storage:        {backend}
Anonymization:  {Enabled/Disabled}
AI Scoring:     {Enabled/Disabled}
Scoring model:  {scoring_model}
```

If anonymization enabled:
> **Back up your pseudonymization key.** It is stored in `.coding-productivity.env` (the `PSEUDONYMIZATION_KEY` field). Losing it means existing hashes become permanently unresolvable. Copy this file to a safe location outside this project.

Display the path to the config file as a clickable reference.

Then:

```
Setup complete. What next?

1. Run /coding-productivity:extract - Start pulling commit data
2. Done for now
```

---

## Re-run Flow (Modify a Section)

When the user chose "Modify a section" in Step 1:

```
Which section would you like to modify?

1. Platform & Token
2. Repositories
3. Storage Backend
4. Anonymization
5. AI Scoring
6. Done - exit
```

For each section, re-run the corresponding step from above. Important edge cases:

- **`PSEUDONYMIZATION_KEY_FORMAT`**: `text` (default) or `hex`. Write `hex` only when the user is loading data hashed by another pipeline with a hex key decoded to bytes; it is locked with the key once data exists.
- **Anonymization**: Check if data exists first (`count commits in storage`). If commits > 0, display as **locked**: "Cannot change while data exists. Delete .coding-productivity/data.duckdb and re-extract to change."
- **Storage backend switch**: Warn "Switching does not migrate data. You'll need to re-extract."
- **Repo removal**: "Removing a repo does not delete existing data. Analysis filters by active repos."
- **AI Scoring model change**: if scores already exist (`count commit_scores > 0`), do not just rewrite `SCORING_MODEL`. Warn: "Changing the scoring model changes the score scale. Existing scores stay on the old model, and the plugin refuses to mix models in one series. Run `/coding-productivity:calibrate` to compare the models, then `/coding-productivity:rebase` to rescore everything." Only change the value if the user confirms, or if they are correcting it to the model that actually produced the existing scores.
- **Existing install without `SCORING_MODEL`**: scoring now requires it. Ask which model produced the existing scores (the newest Haiku available when they were scored) and write that, not the newest model.

After each modification, save config, show updated summary, and return to section selection.
