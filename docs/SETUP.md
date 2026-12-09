# Setup

Everything you need before the first round: what to check, how to install, how to set up, and how to fill in your details. [Back to the README](../README.md)

## What you need

Check all of this **before** you install anything:

- **macOS or Linux.** Windows is not supported.
- **Claude Code 2.1.306 or newer.** Check with `claude --version`, update with `claude update`.
- **git.** The install below fetches this plugin from GitHub with git, and `claude plugin update` uses it too. Check with `git --version`; on macOS that prompts to install the Xcode command line tools, on Debian or Ubuntu use `sudo apt install git`. Nothing in the daily workflow needs git.
- **A direct Anthropic plan** — Pro, Max, Team or Enterprise — signed in with `/login`. An API key turns Claude in Chrome off, and stage 3 then cannot run.
- **Chrome, Edge or Brave**, with the Claude in Chrome extension installed and signed in. WSL does not work for the browser. Only stage 3 needs a browser; stages 1, 2 and 4 run without one.
- **Network and disk space** for the one-time setup. It downloads a Python environment and, if your computer has no working LaTeX, about 250 MB of TinyTeX.

Everything else — the Python packages, LaTeX, the helper extension — setup installs for you.

## Install

Make a folder for your job search. It can be anywhere; everything the plugin writes about you stays inside it.

```bash
mkdir -p /path/to/job-search && cd /path/to/job-search
```

Install the plugin **in that folder**, at project scope. This keeps the plugin, its hooks and its settings inside the folder and leaves your `~/.claude/settings.json` alone:

```bash
claude plugin marketplace add Maaz77/ohmyjob --scope project
```

```bash
claude plugin install ohmyjob@ohmyjob --scope project
```

Now start Claude **in that same folder**:

```bash
claude --model claude-haiku-5-5 --setting-sources project,local --strict-mcp-config --chrome
```

This is the line you use every time, not only the first time. Two things about it matter:

- **Start in the job-search folder itself**, the one you just created — not in `ohmyjob/` below it, and not in your home folder. Project settings and hooks load only from the folder Claude starts in. From a subfolder they do not apply, which means the hooks that keep Claude from pressing Submit are not there.
- **`--chrome` is what connects Claude to your browser.** Without it, stage 3 has nothing to drive.

## Set up

Run this once:

```
/ohmyjob:setup
```

Setup never asks you anything about yourself and never writes your real data. It is safe to run again at any time: it never overwrites a file that already exists.

**What it checks first.** Your Claude Code version (it stops if it is older than 2.1.306); that `ohmyjob@ohmyjob` is installed and enabled at project or local scope (it stops if not, because the never-submit hooks only protect a project where the plugin is enabled); and whether Claude in Chrome answers. A browser that does not answer is only a warning — setup tells you how to turn it on and carries on, because you do not need it until stage 3.

**What it installs.** It asks before each install, and everything goes into the plugin's own data folder (`~/.claude/plugins/data/<id>/`), which is deleted with the plugin: a Python environment, uv's own Python and cache, `uv` itself if you do not have it, TinyTeX only if no LaTeX already on your computer can build the resume template, the LaTeX font caches, and a stable copy of the Chrome helper extension. Nothing is added to your `PATH`, your shell profile, `~/.local`, `~/.cache` or any system folder, and no system LaTeX installation is touched.

**What it creates in your folder:**

```
/path/to/job-search/
  .claude/settings.json          plugin, environment and permissions (merged; your own keys stay)
  .claude/CLAUDE.md              a short guide, and the standing never-submit rule
  ohmyjob/                       your workspace — everything about you lives here
    ohmyjob.json                 the search settings
    Profile.md                   who you are, what you want, your master resume, your stock answers
    Job_Tracker.xlsx             one row per job
    .gitignore                   keeps your personal files out of git
    Default_Resume_Files/        your resumes live here (see below)
    Applications/  Pending-Review/  Needs-Attention/  Submitted/
    .ohmyjob/                    working files: environment, run state — do not edit
```

**The mock persona.** `ohmyjob.json`, `Profile.md`, `Template.yaml` and `Template-CV.yaml` arrive filled in with a made-up person, "Alex Example", so you can see the shape of every file before you write your own. Each of those files carries a marker line (the first line of `Profile.md` and of both templates, and the `"_template": ...` line in `ohmyjob.json`). **You delete that line once the data in the file is yours.** Until you do, the commands that would act on made-up data refuse to run and say which file is still unedited:

| Command | Refuses while |
|---|---|
| `/ohmyjob:find-jobs` | `ohmyjob.json` or `Profile.md` still has its marker — otherwise it would search for Alex Example's jobs. |
| `/ohmyjob:prep-jobs` | `Profile.md` still has its marker, or no usable resume is left. |
| `/ohmyjob:add-job` | `ohmyjob.json` or `Profile.md` still has its marker. |
| `/ohmyjob:retro` | `Profile.md` still has its marker. |
| `/ohmyjob:apply-jobs`, `/ohmyjob:continue-applying` | `Profile.md` still has its marker — otherwise made-up answers would be typed into real forms. |

## Fill in your details

Do these in order: the resumes come first, because the master resume is drafted from them. Stages 1 and 2 will not run until the first four are done.

### 1. Your resumes, in `Default_Resume_Files/`

This folder is where your own resumes live, and it decides what stage 2 can do. There are two ways to fill it, and you can mix them.

**Way one: fill in a template, and let the plugin build the PDF.** Setup puts two templates in the folder, so you can choose the document you want:

- `Template.yaml` — a **resume**: Summary, Work Experience, Projects, Honors & Awards, Certificates, Education.
- `Template-CV.yaml` — a **CV**: Education, Skills, Experience, Projects, Extracurricular Activity, Honors & Awards, Certificates, Presentation, Writing, Program Committees.

Both follow [Awesome-CV](https://github.com/posquit0/Awesome-CV) exactly — the red accent, its page geometry, header and footer. `Template.pdf` and `Template-CV.pdf` next to them are sample builds, so you can see the result before you write a word. A section with no entries is simply left out, and a key that the chosen document does not print gives a `WARNING` line rather than an error.

Copy a template once **per kind of role you apply for**, and name each copy after that role, for example `Data-Analyst.yaml`, `ML-Engineer.yaml`, `Nurse-ICU.yaml`. Fill in your own data, delete the marker line, and build the PDFs:

```
/ohmyjob:build-resumes
```

That builds a PDF next to every yaml in the folder (never the `Template*` files), one line of output per file. `/ohmyjob:build-resumes Data-Analyst.yaml` builds just that one. Each role file is a complete resume on its own; there is no shared base file. Copy the template as many times as you like — one per role is the useful unit, because stage 2 picks the closest one for each job and tailors a copy of it.

**Way two: drop in resumes you already have.** Copy your own finished PDFs into the folder, named after the role (`Nurse-ICU.pdf`), with no yaml beside them. Their layout and format do not matter — they do not have to look like the template at all. The catch: **a ready-made PDF is never tailored.** It is sent exactly as it is. The plugin reads its text to decide whether it fits a job, and if it does, it copies the file into the job's folder and moves straight on to stage 3.

**Change the look of the template (optional).** The colour, the margins, the fonts, the header, or a section the template does not have are changed with one request in words:

```
/ohmyjob:edit-template add a section Selected Projects to the resume
/ohmyjob:edit-template make the accent colour of the CV blue
```

The command works out which document you mean — resume, CV or both — from your words and from the `document:` line of your yamls, and asks when that is still unclear. Both documents are printed by one LaTeX template; the command edits the installed plugin's own file, `resume/resume.tex.j2`, in place, so every build (yours and the tailored ones) in every workspace that uses this install gets the change. It updates `Template.yaml` and `Template-CV.yaml` to match, rebuilds `Template.pdf` and `Template-CV.pdf` to check that both still compile, creates no other file, and tells you what to do in your own role yamls (for a new section, copy its sample lines from `Template.yaml` or `Template-CV.yaml`; your role yamls are never edited for you). A new section is copied as it is when a resume is tailored for a job, and `/ohmyjob:master-resume` does not merge it. Run `/ohmyjob:build-resumes` afterwards to rebuild your PDFs. A plugin update or reinstall replaces the edited file, which is also how to go back to the default template.

Two rules for this folder:

- **A ready-made `X.pdf` must never sit next to an `X.yaml`.** A build writes the PDF next to its yaml and with the same name, so your file would be overwritten.
- **A yaml without a built PDF is not usable.** Run `/ohmyjob:build-resumes` before stage 2. Files that still carry the marker line, and the `Template.*` files, are never used for a real job.

### 2. Draft your master resume

```
/ohmyjob:master-resume
```

This fills in the `# Resume` section of `Profile.md` for you. A script — no model — merges every resume yaml in `Default_Resume_Files/` into one draft: the same job, degree or award appearing in several files becomes one entry, and bullets and skills are pooled. Every PDF that has no yaml is turned into plain text, and Claude adds the facts from that text to the draft. Your old `Profile.md` is backed up to `.ohmyjob/backup/Profile-<timestamp>.md` before anything is written, and if the section already holds your own text you are asked before it is replaced.

It is a merge, not an edit, so **read the draft and revise it by hand** in the next step: remove what is not true, fix what reads badly, add what none of your resumes mentioned, put in the numbers. Everything stage 2 writes on your behalf comes out of this section.

### 3. `Profile.md`

Three sections matter, and two more are optional (below). The file carries no guidance text, and every answer it ships with is mock data: replace them all with yours, and then delete the marker line at the top of the file:

- **`# Fit Preferences`** — three fields: `**Seniority / experience level:**`, `**What I'm looking for:**` and `**Dealbreakers:**`. The screener in stage 2 judges every posting against these before it looks at anything else. "What I'm looking for" is the main test: a job that is not what you asked for scores low however well your skills match. A dealbreaker you listed, or a role far above or below your stated level, drags the score down, and the rejection note quotes your own words back to you. Write it as if you were briefing a recruiter in three lines.
- **`# Resume`** — your master resume, and **the only source of facts for every tailored resume**. If a fact is not here, it will never appear on a resume. Step 2 drafted it from your resume files; go through it now and make every line true, with numbers where you have them. It starts with header lines (`- Name: First Last`, email, phone, address, links — your first name becomes the prefix of your resume file names) and then uses these `##` subsections. Leave out the ones you do not need:

  | Subsection | What goes in it |
  |---|---|
  | `## Summary` | Two or three sentences on who you are professionally, your field and your strongest skills. |
  | `## Work Experience` | One block per role, newest first: `### <Role> \| <Company> \| <Location> \| <Dates>`, then one `- bullet` per achievement, with numbers where you have them. |
  | `## Education` | One block per degree: `### <Degree> \| <School> \| <Location> \| <Dates>`, then `- bullet` lines for a thesis, grade or honours. |
  | `## Skills` | One line per group: `- **<Label>:** skill, skill, skill`. |
  | `## Projects` | `### <Title> \| <Repo>`, then `- bullet` lines. |
  | `## Honors & Awards` | One line per award: `- <Award> \| <Event or giver> \| <Location> \| <Date>`. |
  | `## Certificates` | One line per certificate: `- <Certificate> \| <Issuer> \| <Credential id, may be empty> \| <Date>`. |
  | `## Extracurricular Activity` | Volunteering and clubs: `### <Role> \| <Organisation> \| <Location> \| <Dates>`, then `- bullet` lines. |
  | `## Presentation` | Talks you gave: `### <Talk> \| <Event> \| <Location> \| <Date>`, then `- bullet` lines. |
  | `## Writing` | Articles and publications: `### <Role> \| <Publication> \| <Location> \| <Dates>`, then `- bullet` lines. |
  | `## Program Committees` | One line per committee: `- <Position> \| <Committee> \| <Location> \| <Date>`. |

- **`# Follow Up Questions`** — the answers that stage 3 reuses on application forms, including your work authorization and visa status per country. A numbered list, one line per item: `1. Question? Answer.` Keep the heading exactly `# Follow Up Questions`. The shipped list holds only questions that most forms ask. The questions under the "Tech roles" line are asked on tech-job forms: if you are not applying to tech jobs, delete that line and every question below it, up to `# Work Authorization`. A worker answers an ordinary question itself and lists the answer under "Drafted answers" in the job note: check them before you submit. It stops and asks you only for a legal status (work authorization for a country that `# Work Authorization` does not cover, citizenship, clearance, criminal record) or a number or credential (years of a skill, a degree, a salary figure) that this file does not answer. Your answer is saved here with the next number, so the same question is never asked twice. Before the run, `/ohmyjob:apply-jobs` asks for the `# Work Authorization` line of each job country that has none.
- **`# Work Authorization`** — optional, but without it stage 2 can drop a posting for a visa, citizenship or clearance requirement only when a `# Follow Up Questions` answer names the country. Both the script pre-pass and the screener read this section. One line per country, `- <Country>: <status>. your own words`, where the status starts the line and is `citizen`, `permanent resident`, `authorized` (you may work there without sponsorship) or `needs sponsorship`; `- EU: ...` covers every EU country without a line of its own; the section's last line is `- Security clearance: none`, which says you hold none, or names the clearance you hold. A country you leave out is never a reason to drop a job. Existing workspaces need no change: add the section when you want the rule.
- **`# Languages`** — optional. One line per language, `- <Language>: your own words`. The list is read as complete: a language you leave out is one you do not have, so list every language you speak, half-spoken ones too. There is no level test: a language named here counts as met whatever level a posting asks for or your line claims, so the words after the colon are for you and for the forms. Keep the `# Follow Up Questions` answer on which languages you speak (item 14 in the shipped list) in agreement with this section. It drives the `lang` drop of freehire postings written in a language you did not list and the screener's language dealbreaker. A name the filter does not know turns the drop off for that run with a warning. Existing workspaces need no change: the filter is off until the section is added.

### 4. `ohmyjob.json`

Set your boards, your search terms, your location and country, and whichever filters you want. Every field is in the [settings table](SETTINGS.md#settings-ohmyjobjson) below — the file is plain JSON with no room for comments, so that table is the only guide. Delete the `"_template"` line when the values are yours.

### 5. Set up Chrome

Only stage 3 needs this, so you can leave it until you get there — but do all five steps before your first application run, because each one of them blocks the run on its own.

1. **Install the Claude in Chrome extension** in Chrome, Edge or Brave, from the Chrome Web Store, and sign in to it with the same Anthropic account you use in Claude Code. This is the extension that lets Claude see and click pages at all.
2. **Load the ohmyjob helper extension.** It opens page pop-ups — a sign-in window, for instance — as ordinary tabs, so the application workers can reach them, and it groups finished tabs for you. Setup prints its folder path. In Chrome open `chrome://extensions`, switch on **Developer mode**, click **Load unpacked** and choose that folder. The folder is inside `~/.claude/`, which macOS hides in the file picker: press **Cmd+Shift+.** to show hidden folders, or **Cmd+Shift+G** and paste the path. Keep the folder where it is: it survives plugin updates.
3. **Allow the Claude extension on the sites you will use** — the job boards and the company career sites. Open the Claude extension's settings in Chrome and grant per-site access there. These permissions live in the extension and nothing in this plugin can set them for you.
4. **Sign in to the job boards in that Chrome profile** — LinkedIn above all, and any other board you search. The workers use the session that is already in the browser; they never type a password, and a site that asks for one stops the job with a note instead.
5. **Sign in to Google in that Chrome profile**, with the account whose email is in your `Profile.md`. Many career sites offer "Continue with Google", and that is the one sign-in route the workers can take on their own. Without it, every site that puts a wall in front of its form ends the round at "Needs Attention" for you to handle by hand.

## Start the web UI (preview)

The page runs the commands that stages 1, 2 and 4 and the helpers use. Stage 3 and `/ohmyjob:setup` stay in Claude Code.

Prerequisite: the folder was set up in Claude Code with `/ohmyjob:setup`, with the plugin installed at project scope as above. The server does not install the plugin and starts no command in a folder without it.

From a checkout of this repo:

```bash
uv run --group server python server/app.py /path/to/job-search
```

Add `--port 8766` to change the port (default 8765). Open the address it prints; it holds a token that is new at every start and is stored in a cookie. Pass the job-search folder itself, not `ohmyjob/` below it.

The server uses the same settings as the Claude line above (`claude-haiku-5-5`, project and local settings, no other MCP servers) and has no browser. Stop it with Ctrl-C.

## Run the web UI in Docker (preview)

The image runs the same server with the plugin inside, so the page works on any OS without installing Claude Code, uv or TeX. Stage 3 stays in Claude Code: it needs a browser.

You need Docker and an Anthropic API key. Every run is billed to that key. A claude.ai login is not supported in the container.

Build the image from a checkout of this repo:

```bash
docker build -t ohmyjob .
```

Run it with your job-search folder mounted:

```bash
docker run --rm -p 127.0.0.1:8765:8765 -v /path/to/job-search:/job-search -e ANTHROPIC_API_KEY ohmyjob
```

`-e ANTHROPIC_API_KEY` passes the key from your shell's environment, so it is never written on the command line. Open the address the container prints. The container refuses to start when nothing is mounted at `/job-search`.

Publish the port on `127.0.0.1` only, and keep both port numbers equal. To change the port, pass `--port N` after the image name and publish `127.0.0.1:N:N`. The server accepts only a `Host` of `127.0.0.1:<port>` or `localhost:<port>`.

At every start the container runs setup's bootstrap on the mounted folder. A fresh folder gets a workspace with the mock persona. An existing folder keeps its files, but `ohmyjob/.ohmyjob/env.sh` is rewritten with the container's paths. If you also use the folder in Claude Code on the host, run `/ohmyjob:setup` there again before your next command there.

There is no `/ohmyjob:setup` in Docker and no browser. The container keeps nothing: an `/ohmyjob:edit-template` change lasts only until the container is removed. On Linux, the container user is uid 1000, so the mounted folder must be writable by it.

On Windows (PowerShell), mount a folder like this:

```powershell
docker run --rm -p 127.0.0.1:8765:8765 -v C:\Users\you\job-search:/job-search -e ANTHROPIC_API_KEY ohmyjob
```

Stop it with Ctrl-C.

Next: [the four stages](STAGES.md).

[Back to the README](../README.md)
