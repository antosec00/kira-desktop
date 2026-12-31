# Kira Desktop user guide

*[Leggi in italiano](../it/GUIDA_UTENTE.md)*

Kira Desktop is a native application for working with a language model on your
projects: reading and editing files, running commands, consulting the web,
coordinating a team of agents and keeping memory and results on your computer.
This guide explains how it is organized, how it is used day to day and what its
real limits are. The linked topic guides go deeper into each subject.

## Table of contents

1. [What Kira is and how it is organized](#what-kira-is-and-how-it-is-organized)
2. [First steps](#first-steps)
3. [The interface](#the-interface)
4. [Writing requests](#writing-requests)
5. [Reading results](#reading-results)
6. [Managing chats](#managing-chats)
7. [Context and memory](#context-and-memory)
8. [Providers at a glance](#providers-at-a-glance)
9. [Integrated browser and Kira's Computer](#integrated-browser-and-kiras-computer)
10. [Agent teams](#agent-teams)
11. [Project research](#project-research)
12. [Kira's Soul and Knowledge and tools](#kiras-soul-and-knowledge-and-tools)
13. [Workspace and native actions](#workspace-and-native-actions)
14. [Settings](#settings)
15. [Closing, restarting, data and backups](#closing-restarting-data-and-backups)
16. [Keyboard shortcuts](#keyboard-shortcuts)
17. [Frequently asked questions and common problems](#frequently-asked-questions-and-common-problems)

## What Kira is and how it is organized

### Projects, chats and the local service

Kira organizes work into **projects**. A project is a folder on your computer
with a name, optional instructions and a permission level. Inside a project you
open one or more **chats**: each chat has its own conversation, its own draft,
its own tools and results. In the sidebar you first choose the project and then
the chat; each chat shows only its own history.

Behind the window runs a **local service**, a separate process that executes
requests, talks to the providers, records every operation and keeps the history
in a database on your computer. The window is only a view onto that service:
you can close and reopen it while the work continues, and the colored dot at
the bottom of the sidebar tells you whether the window is connected to the
service. The service runs one autonomous job at a time for each project.

### The model reasons, Kira executes

The model (the one you choose among the connected **providers**: Ollama, Codex,
Direct OpenAI, OpenAI API, Google Cloud, Kira Cloud, DeepSeek, Claude Code, OpenRouter with your own key)
decides what to
do and writes the responses. Kira provides the tools — reading and writing
files, commands, browser, memory, teams — and runs them within the permissions
you gave the project. The choice of model is yours, chat by chat.

### Tool receipts are the proof of what happened

Every operation Kira performs leaves a **receipt**: a row in the conversation
with the name of the operation, the path or the command, the outcome recorded
by the service and the original data. Receipts are the source to consult to
know what was really done. Text from the model saying "I ran the command" is a
narrative: it must be compared with the receipts. In the same way, the
**Completed** status of a request confirms that the turn has ended, not that
the result is correct: to judge that, rely on responses, receipts, artifacts
and your own verification.

![The Kira window with the conversation in the center and the sidebar](../images/chat-dark-en.png)

## First steps

### Starting Kira

If you installed Kira on Windows with the setup program, open it from the
**Kira Desktop** shortcut on the Desktop or in the Start menu. If you installed
the Ubuntu package, open **Kira Desktop** from the applications menu (with WSL
it also appears in the Windows Start menu) or run from any folder:

```sh
kira-desktop
```

`kira-desktop --version` prints the installed version. The short command `kira`
opens [Kira Terminal](#kira-terminal) instead. In WSL a working graphical
session is required, for example WSLg. The differences between the native
Windows installation and the WSL one are in
[Installation](INSTALLATION.md#native-installation-on-windows-10-and-11).

To start from the source code, open a terminal in the root of the repository
(where `pyproject.toml` is):

```sh
uv sync --frozen
uv run kira-desktop
```

This mode requires `uv` and a supported Python environment. The folder you
launch the command from does not automatically become a project: you choose it
in the interface. Requirements, packages, profiles and data paths are in
[Installation](INSTALLATION.md).

At launch a small window with Kira appears at once; when the interface is
ready, a loading screen with the mascot shows the real steps: starting the local
service, loading projects and chats, the models of the selected provider. It
disappears by itself when Kira is ready, and in any case a few seconds after the
service answers; if the wait gets longer, **Continue without waiting** lets you
in while the rest finishes loading. With **Reduce motion** the screen stays still.

### Kira Terminal

`kira` opens Kira in the terminal, in the folder you are in: the same projects,
chats, accounts and permissions as the window, because both talk to the same
service. If the folder (or a folder that contains it) is already a project,
Kira Terminal opens it and, when it is a parent folder's project, says so; a
project on the home folder or on the root of a drive counts only for that
folder. Otherwise it asks once whether to create it: a project created from the
terminal always starts **Read only**, and `/permissions` changes that. In the
home folder or the root of a drive it asks for an explicit confirmation.

`kira` works in any terminal, on Ubuntu and on Windows (in a terminal opened
after the installation). Kira Terminal also opens from the **Kira Terminal**
menu entry: on Windows in the Start menu, where it starts in Windows Terminal if
it is installed, otherwise in a console; on Linux in the application menu. From
the menu it starts in your home folder, and Kira offers the projects you already
have. Up to 0.45 `kira` opened the window: now the window opens with
`kira-desktop`, from the icon or from the menu.

The conversation stays in the terminal's history; below are the text field and
a status line. **Enter** sends, **Alt+Enter** or **Ctrl+J** (or `\` and
**Enter**) starts a new line, **Esc** stops Kira, **/** opens the commands
(`/chat`, `/new`, `/projects`, `/model`, `/usage`, `/permissions`, `/providers`,
`/sound`, `/animations`, `/mouse`, `/help`, `/exit`) and **@** suggests the
project's files and folders. `kira -c` continues the project's latest chat, even
one started in the window: at start, in a project that already has chats, Kira
Terminal names the last one and when you used it. Kira Terminal starts on a
clean screen: what was there goes up into the terminal's history, nothing is
erased (not with `kira -p` or `TERM=dumb`).

The text field works like an ordinary text field. **Shift+arrows** select, with
**Ctrl+Shift+←/→** by words and **Shift+Home/End** to the edge; with the mouse a
click moves the cursor, dragging selects and a double click selects a word. With
text selected, typing or pasting (the terminal's **Ctrl+V**) replaces it,
**Backspace** and **Del** delete it, **Ctrl+C** copies it and the selection
stays (a second **Ctrl+C** copies again), **Ctrl+X** cuts it (**Ctrl+Y** puts it
back). Without a selection **Ctrl+C** empties the field, and **Ctrl+Z** brings it
back as it was; with the field empty, while Kira works, it stops it, and twice
in a row it quits. When Kira waits for your decision or for an answer to one of
its questions, **Ctrl+C** does what **Esc** does: it stops Kira (the decision
counts as cancelled) and leaves what you wrote in the field alone. **Ctrl+Z** undoes the last change in the field, again and
again; it never touches decisions or messages already sent (**↑** brings those
back). **Esc** clears the selection and, while Kira works, stops it: **Esc**
always stops Kira. Copies go to the clipboard through OSC 52, which Windows Terminal
understands; on a Linux desktop also through `wl-copy`, `xclip` or `xsel`, when
they are there. Kira says «Copied» only when it knows (Windows Terminal, or the
system's tool succeeded); otherwise it says the text is on the clipboard only if
the terminal handles it.

The wheel scrolls the terminal's history, but its first notch does not scroll:
it leaves the mouse to the terminal, and the next notches scroll. A click on the
conversation does the same, so you select and copy it by dragging as usual; the
first key you press brings the mouse back to the field. Windows Terminal's
**Shift+drag** and **Shift+wheel** always work. The first right click (which
pastes in Windows Terminal) also leaves the mouse to the terminal and does not
paste: a second one is needed, or **Ctrl+V**, which always pastes. `/mouse no`
always leaves the mouse to the terminal (**Shift+arrows** still select in the
field); `/mouse yes` turns it back on, and it is on by default. Over `ssh` on a
slow network a drag may arrive broken: if it happens, `/mouse no`. If Kira
Terminal is closed by force (`kill -9`) and the terminal keeps the mouse on
(clicks write odd characters), the `reset` command fixes it.

The field stays usable down to 20 columns; in a narrower terminal a line asks
to widen it.

While Kira works, the status line says what it is doing (reading, running,
writing), for how many seconds and, with Kira Cloud, the month's quota. At rest
it shows the project's permission with a dot: green **Read only**, yellow
**Project write**, orange **Trusted host**, red **Full access**. A turn's tools
take one line each, with the result in short; changes to files show the first
changed lines, with their line numbers. **Ctrl+O** opens the details: during a
decision, the decision's; otherwise the tools of the last turn, with the whole
commands, their output and every change.

Kira knows it is in the terminal. The Canvas and the previews exist only in the
window: in the terminal Kira does not use them, and puts the content in its
reply or, if the permission allows it, in the project's files. Pictures are not
shown in the terminal: Kira Terminal says how to open them.

The terminal tab follows Kira: «Kira · working», «Kira · waiting for you»,
«Kira · done»; in Windows Terminal the progress ring turns too. When Kira
Terminal closes, also from outside, the tab gets back its previous title where
the terminal allows it; elsewhere it is left without a title. After more than
30 seconds of work the terminal sounds when Kira finishes or stops to wait for
your decision; not when you stopped it (Esc, Ctrl+C). `/sound` turns the sound
off or on again. `/animations` turns the
animations off or on; they also stay off with the window's **Reduce
motion** or when Kira Terminal starts with `KIRA_TERMINAL_ANIMATIONS=0`.
The choices of `/sound`, `/animations` and `/mouse` are kept for the next
starts. With `NO_COLOR` Kira Terminal uses no colors; with fewer colors (256 or 16) it uses those the terminal shows. In
the old Windows console (outside Windows Terminal) it uses only signs its font
has: for example `›` instead of `❯`.

In `/providers`, **Ctrl+A** opens the chosen provider's account. Kira Cloud and
Codex sign in from the browser; Codex can also sign in with a code entered on
any device, which works over SSH. When the Codex sign-in is no longer valid,
Kira says so and how to sign in again.

For **OpenAI API**, use `/providers` and **Ctrl+A** to enter the key in the
masked field and check the connection. Select a model with `/model`. In
the same account panel you can set a manual **Euros per 1 USD** rate.
At the end of the turn, Kira shows the tokens reported by OpenAI and the
estimated token cost when the rates are known.

When Kira asks for a decision, nothing you type takes it: the choices become
active after a second without typing, and they need their letter (**y** allow
once, **a** always, where the window offers it, **n** decline) or **↑↓**, then
**Enter**; a letter followed by more text stays in the field. The decision's box
sums up the request (command, why, folder): a long path goes on the next line;
the command takes at most three lines, the reason four and the folder two, and
the box says how many are left out. In a low terminal the rows get shorter
still, so the choices, how to choose and the border are always on screen:
below 12 rows the notes take one line each and, if need be, the reason and the
folder make room (counted among the lines left out); **Ctrl+O** shows all the
details.

Only Kira sets colors. Control sequences that come from outside (from a model,
a command's output, a file or a title) are removed before they are shown, so
they cannot change the title or the clipboard, or hide a part of a command.
When the decision's box removes any, it says so: **Ctrl+O** shows the request
as it is. The characters that change the direction of the text (which some
terminals could use to show a part of a command in another order) are removed
too. In a decision's box, instead, every invisible character (text direction,
zero width and the like) shows as a yellow mark, for example `‹U+202E›`, with a
note: what you see is exactly what will run.

`kira -p "request"` sends one request and prints the answer, for scripts; with
`--json` it prints one JSON object. In this mode the decisions Kira asks for
are declined, unless `--allow` is given. When the output goes to a pipe or a
file, the answer arrives unchanged, byte for byte; when it goes straight to the
terminal, Kira removes control sequences and control characters (but newline
and tab), and does the same with error messages (and with the characters that
change the direction of the text). To get the exact bytes on
screen, go through a pipe, for example `kira -p "request" | cat`. With
`--json` control characters are written as `\u…`: whoever reads the JSON gets
the same characters. In a pipe or a file Kira always writes UTF-8, on Windows
too (where the system's encoding is often cp1252), and the JSON (`--json`,
`kira rpc`, `kira doctor` and the errors) is plain ASCII, with `\u…` for every
other character: it arrives right whatever encoding the reader uses. A
character the console cannot show becomes «?», never an error.

### Kira Terminal alone

Kira Terminal can also be installed alone, without the window: for example on a
server, in WSL without a graphical session, or on a computer you use over SSH.
On Ubuntu 24.04 and 26.04 it is the `kira-terminal` package
(`kira-terminal_ubuntu24.04_amd64.deb` or `kira-terminal_ubuntu26.04_amd64.deb`),
on Windows the installer `kira-terminal_windows_amd64_setup.exe`, for
your user, with a **Kira Terminal** entry in the Start menu. It opens with
`kira`; there is no `kira-desktop` command.

It has the same service, the same projects, chats, permissions and Kira tools on
files and commands, image attachments and the providers: Kira Cloud, Kira
Local (preview), Codex, Claude Code, the providers with a key and the others.
Kira Cloud signs in from the browser, also on another device (the address shows
in the terminal, useful over SSH), or with **Use a Console token**; Codex also
with a code. Keys stay in files only your user can read. `kira -p`,
`kira doctor` (service and providers), `kira rpc` and `kira stop-service` are
there too.

The window is not there, nor what lives in the window: the icon next to the
clock and the start with the computer, Kira Spotlight, Kira's browser and
Computer, Studio, the Canvas with its previews and picture editing. Kira knows
it and does not offer them; if you ask for them (for example `kira --window`,
`kira spotlight`, `/spotlight` or `/editor`) it answers with one line saying
they are only in Kira Desktop.

Kira Desktop includes Kira Terminal too. Close Kira (window and terminals)
before switching edition. To switch from one edition to the
other, install the other one: on Ubuntu the two packages exclude each other, so
`apt` offers to remove the installed one; on Windows use the other edition's
installer. Profile, projects, chats and sign-ins stay, because they live in your
data folder and not in the program's. If the previous edition's service is
still running and idle, Kira stops it and starts its own; if it is working,
Kira says so: when it has finished, stop it with `kira stop-service`. On
Ubuntu, if **Start Kira with the computer, by the clock** was on in Kira Desktop, Kira
Terminal removes the entry left behind
(`~/.config/autostart/kira-desktop.desktop`) the first time it starts, since it
would no longer start anything; an entry you wrote yourself stays. To remove it
by hand: `rm ~/.config/autostart/kira-desktop.desktop`.

**Updating.** At start Kira Terminal checks, at most once a day, whether there
is a new version and says so in one line; it follows the window's **Check for
updates at launch and every day** setting, and a version skipped in the window
is not announced. `/update` checks right away; `/update off` and `/update on`
turn the check off or on again. Kira Terminal downloads packages only on request.
`kira update` downloads or reuses the package for the same edition and system
and verifies the signature, checksum, edition and version.
On Ubuntu it shows the installation command and runs it after you confirm and
the idle service has stopped. The installer checks the checksum again on its
private administrative copy before passing the package to APT with `--no-remove`.
Without an interactive terminal or without `sudo` it only prints the commands
to run. On Windows, after you confirm, it starts the verified installer. While
`apt` or the installer is working, no window and no `kira` starts the service
again: they answer «Kira is updating: try again shortly.». `kira update` works
for Kira Desktop too; if Kira Desktop is open (the window, or only the icon by
the clock) it installs nothing and asks you to update from the window
(**Settings → Local data → Updates**) or to close it and try again.

### Choosing providers at the first start

In a new installation every provider is off and Kira contacts none of them. At
the first start **Welcome to Kira** opens:

- **What Kira found**: graphics card (name and memory), RAM and Ollama
  (installed and how many models it has on disk, or "not found"). The check is
  local and read-only: it reads Ollama's model files without starting it, uses
  `nvidia-smi` as Kira Local does and looks whether the Codex and Claude Code
  programs exist without running them. This information does not leave the PC.
  When something cannot be read, the row says "Not detected".
- **Recommended for you**: up to three providers that suit that computer, each
  with **Turn on** (it becomes **On ✓**; another click turns it off). Kira Local
  is recommended when its own check would pick the graphics-card engine and
  Ollama has at least one model on disk; the card states the size of the engine
  it downloads on first use (turning it on downloads nothing). Ollama is
  recommended when it is installed; otherwise, on a PC that suits local models,
  **Download Ollama** appears and opens only `https://ollama.com/download`. Kira
  Cloud is always recommended; the places left go to Codex or Claude Code when
  their programs are on the PC, otherwise to OpenAI · ChatGPT.
- **All other providers**: the rest, each with a switch and what it needs
  (account, key, a server of yours…).
- **Start** (available with at least one provider on): when a provider that is
  on asks for a sign-in, a key or an address, **Models** opens on it to complete
  it. Otherwise you go to the chat. **Skip for now** (or Esc) closes the window
  and keeps your choices. If you have never enabled a provider, it opens
  again the next time you start Kira.

Use **Tab** and **Shift+Tab** to move between controls in either direction.
The window brings each focused control into view even on a small screen.
Press **Enter** or **Space** on a switch to change your selection.

Open it again at any time from **Help → Choose providers…** or from the **Choose
providers** button the composer shows when no provider is on. Upgrading from an
earlier version does not show this window.

### Getting started

On first launch the start screen offers **How Kira works**, which opens the
**Getting started** guide: project folder and permissions, provider and model,
resuming work. You can open it at any time from **Help → Getting started**.
The **Next step** hint above the conversation closes with **Hide**;
Kira remembers the choice and you can show it again from **Settings → Work**.

### Creating your first project

1. Press **New project** (**Ctrl+N**), give it a name and choose an existing
   folder with **Browse…** (see
   [The folder and file chooser](#the-folder-and-file-chooser)). You can add
   project-specific instructions: the
   model receives them on every turn.
2. Choose the permissions from the table below and press **Create project**.
   You can change them later from **Actions → Project permissions**, when there
   is no active work in the project.

| Permission | What it allows |
| --- | --- |
| **Read only** | Reading and searching the project files. Changes and commands are refused by the service. With Codex commands still run, in Codex's read-only sandbox ([what it guarantees](PERMISSIONS_AND_SECURITY.md#codex-with-the-lowest-permissions)). |
| **Project write** | Reading and writing the project files. Commands run by Kira are not authorized; with Codex commands run in the Codex sandbox, which writes only inside the project ([what it guarantees](PERMISSIONS_AND_SECURITY.md#codex-with-the-lowest-permissions)). |
| **Trusted host** | As above, plus commands run with your user's permissions on the system where Kira runs. File tools stay within the project, but the working folder is not a sandbox: a command can read the rest of the system and use the network. On Linux, when the system allows it, Kira blocks writes outside the project for the commands it runs itself; it does not on Windows, nor for Codex and Claude Code commands. |
| **Full access** | Like Trusted host, plus reading, searching and writing outside the project too, in the folders accessible to your user. Operating-system permissions apply, with no automatic administrative privileges. |

"Host" means the system where the app runs: Linux, the Linux environment of
WSL, or Windows with the native installation. Choose **Trusted host** only for
projects and models you trust: what is really restricted, case by case, is
explained in
[Permissions and security](PERMISSIONS_AND_SECURITY.md#what-trusted-host-really-restricts).
With **Full access** the project folder remains the starting point
for relative paths (you can give `../nearby-folder/file.txt` or an absolute
path). File tools ask for the current content before overwriting and do not
follow symbolic links. In **Settings → Work → New project permissions** you
choose the preselection for future projects; existing ones do not change. All
the details are in [Permissions and security](PERMISSIONS_AND_SECURITY.md).

To remove a project from Kira's list without touching the folder or any of your
files on disk, open the project's context menu in the sidebar (right-click or
the **⋮** button), **File → Delete project…**, or **Project memory and
instructions → Delete project…** and confirm in the summary dialog. Deletion
requires that no runs, Teams or manually controlled browsers are active in the
project.

### Connecting a provider

Open **Models** in the sidebar. The providers are a row of buttons: **Kira
Cloud**, **Ollama**, **Codex**, **OpenAI · ChatGPT**, **OpenAI API**, **DeepSeek API**,
**DeepSeek Web**, **Claude Code**, **Google Cloud · Vertex AI**, **Kira Local
(preview)**, **OpenAI-compatible endpoint**, **Claude API** and
**OpenRouter with your own key**. The buttons use short names: in the rest of the app and in this
guide the same providers are called **Direct OpenAI · ChatGPT**, **DeepSeek
Account**, **DeepSeek Web · experimental** and **Claude Code · personal use**.
Below, a line reports the provider status with a
colored dot (green connected, amber to be connected or without models, red
unavailable, gray disabled), the **Disable provider** / **Enable provider**
button (a provider that is off is neither contacted nor used; saved sign-ins and
keys stay) and the action to take, if any, for example **Sign
in to your Kira account**, **Sign in with Codex**, **Continue with ChatGPT** or
**Configure OpenRouter**. Press
**Refresh** to re-read the catalog, then choose a model with **Use model** and,
when the model declares it, a reasoning level.

With **Kira Cloud** enabled and your account connected, Kira checks the
catalog every 15 minutes and after your computer wakes from sleep. The
**Kira Cloud** panel shows when the last update succeeded. In Kira Terminal,
use `/model` to see the local time. If the picker was already open, reopen
it to see the updated list.

If a model you used in a chat is no longer in the Kira Cloud catalog,
select **Choose another model**. Your conversation and draft stay in
the same chat. Review the message and send it when you’re ready.
In Kira Terminal, open `/model` to choose a replacement and bring the
text back to the prompt.

If the catalog won’t load, select **Service status** in the **Kira Cloud**
panel to check chat, image generation and text to speech.

![The Models page with the providers and the model cards](../images/models-en.png)

A model listed in the catalog does not prove that you are entitled to use it:
the first successful response confirms that. Kira does not change the model on
its own: if a request is refused, the error stays visible and the chat keeps the
chosen model. There are two exceptions, which apply to the single request, are
reported by a notice in the chat and do not change the selected model:

- with **OpenRouter** free models (`:free` and `openrouter/free`), when the
  chosen one is saturated or does not answer Kira completes the request with
  another free model;
- with **Google Cloud · Vertex AI**, when the quota is exhausted or the model
  does not answer Kira may complete the request with a lower Gemini model, as
  long as the default option **Automatically fall back to Gemini 3.1 Pro /
  Flash** stays active in **Models → Google Cloud**; if you connected several
  Google accounts, Kira alternates them.

Details are in [Providers](PROVIDERS.md#principles-shared-by-all-providers).
Connecting each provider is described in [Providers](PROVIDERS.md) and
summarized later in [Providers at a glance](#providers-at-a-glance).

### The first request

Go back to the project, write a concrete request — for example "read
`README.md`, fix the typos and show me the differences" — leave the **Execute**
mode and press **Send** or **Ctrl+Enter**. The model's response and the tool
receipts appear in the conversation; below the conversation, the activity line
shows what Kira is doing and for how long. **Stop** asks for the current turn
to be interrupted. The first send saves the chat and gives it a title derived
from the request.

## The interface

### The top bar

Above the conversation there is a single bar. On the left you find the sidebar
button and the **project › chat** path. On the right there are only icons:
hover over them with the pointer to read their name.

| Icon | What it opens |
| --- | --- |
| **Research** | The [Project research](#project-research) registry. It carries the number of proposals to review. |
| **Resume** | **Resume work**: last outcome, interrupted activities, next step and saved tools (**Ctrl+Shift+R**). |
| **Actions** | **Quick actions**, the searchable list of all functions (**Ctrl+Shift+P**). |
| **⋯** (**More**) | The rarely used commands: **Export chat as Markdown…**, **Export project memory…**, **Open project folder**, **New project…** (**Ctrl+N**), the Kira account and **Settings**. |
| **Work panel** | The [work panel](#the-work-panel) beside the chat, with the **Session**, **Files** and **Activity** tabs (**Ctrl+Shift+D**); Kira remembers whether you keep it open. |
| Theme switch | Switches between light and dark theme. |

When the window is narrow the project name gives way to the chat title.

### The sidebar

At the top there are the logo and the button that shrinks the bar to icons.
Right below is **New chat** (**Ctrl+Shift+N**), highlighted in the accent
colour, then **Search** (**Ctrl+K**), **Activity**, **Team**, **Knowledge and
tools** and **Models**. Then comes the **Projects** section: its title opens
the overview of all projects, the funnel filters the chats (**All**,
**Pinned**, **Unread**, **Archived**) and **+** creates a new project
(**Ctrl+N**, also from **File → New project…**).

At the bottom is the **account card**: the initial of your name, the name, the
Kira Cloud plan and the monthly quota used (for example **Kira Start · quota
37%**; with a service that still counts in credit, the available credit). The dot on the initial shows the
connection to Kira's local service (green connected, amber not; its tooltip
gives the status, and when the connection is missing a warning line also
appears above the card). A click on the card opens the account panel with the
monthly quota and today's Kira Eco; without a Kira Cloud account the card says
**Sign in to Kira**. The gear next to it opens **Settings**. In Kira Cloud
chats the line under the composer reads **Monthly quota X% · Kira Eco today
Y%**; a click opens the panel with the two bars and the part used by this chat
(see **Kira Cloud** in the Providers guide). With a service that still counts
in credit the credit appears only on the card.

The sidebar has three states: **Whole**, **Icons only** (the same entries
remain, with the name shown on hover, plus the account initial and the gear)
and **Hidden**. The button next to the logo, the one at the top left of the top
bar and **Ctrl+B** cycle through the states; the choice is saved in **Settings →
Work → Sidebar**. When a newer version of Kira exists, **Update to <version>**
appears in the sidebar and opens the update window (see [Updates at a
glance](#updates-at-a-glance)).

In the **Projects** list a small mark indicates the current chat;
next to the chats of the open project appear signals of activity or attention
(a pending question, an error). The signals concern only the already loaded
chats of the open project: the absence of a signal says nothing about the chats
of other projects.

### The composer and the chips

The composer is as wide as the message column, starts compact and grows with
the text; long text scrolls while keeping selection and cursor. Below the
text, in the same card, there is a single row of commands:

- **+** opens the tools menu (see below);
- the **mode** chip (**Execute**, **Plan**, **Review**, **Recap**);
- the **model** chip, which summarizes provider, model and reasoning (a long
  name is shortened; hover to read it in full) and opens the **Provider, model
  and reasoning** window.

On the right you find the **context ring**, which fills as the chat takes up
the model's context window: its colour turns orange and then red near the
limit, its tooltip gives the context used, tokens and cost, and a click opens
**Usage**. Then the **microphone** for dictation and **Send**
(**Ctrl+Enter**). Dictation is available only on Linux, when the computer has
an audio recorder (`pw-record`, `parecord`, `arecord` or `ffmpeg`) and a
transcription engine (the Whisper program, or whisper.cpp with
`whisper-cli`): it transcribes in the interface language and the audio never
leaves the computer. whisper.cpp has no model of its own: download one (for
example `ggml-base.bin`, which also understands Italian) and put the path of
the file in the `KIRA_WHISPER_MODEL` variable, for example with
`export KIRA_WHISPER_MODEL="$HOME/whisper/ggml-base.bin"` in `~/.profile`,
then log out and back in. Models with `.en` in their name and the distil
models (for example `ggml-distil-large-v3.bin`) understand only English: Kira
uses them only with the English interface. If something is missing, or if Kira
cannot read the model, **Dictation unavailable** takes the microphone's place,
with what to do when you hover over it.

If you switch chats or projects while recording or transcribing, Kira saves
the text in the original chat’s draft and skips automatic sending for that
dictation. Deleting the chat or project cancels the dictation.

While work is in progress **Queue** appears, which adds a
separate request, and **Send** becomes **Send guidance**.

Some chips appear next to the model only when they need attention:
**Questions** with the number of expected answers (red when there is an
error), **Team** when a team is paused, has an assignment or is working, the
**automations** summary when some are active, and **Queue N** when requests
are waiting. In a narrow column the chips show only their icon and the two
groups arrange themselves on two rows.

### The Provider, model and reasoning window

Press the model chip: a window opens above the field with provider, model,
reasoning level (for the providers that offer it), session, the provider
status text and **Refresh models**. With Ollama there is also **Tools**, which
is chosen for new chats (it is on when the model declares tool support): in a
chat already saved it stays locked. The
conversation does not move. **Esc** or a click outside closes it. You can open
it while the agent works to check the choices, but provider, model and
reasoning can be changed only when no work is running in the project; the
current turn keeps the model, session and permissions chosen at its start.
With **Open the model options with the chat** (in **Settings → Work**) the
window appears on its own every time you enter a chat.

When a provider offers many models, aids for finding one appear below the
selectors, the same as on the **Models** page:

- **Search for a model**: type part of the name or of the maker; **Enter**
  opens the list of results.
- **All · Text · Images · Audio**: show only the models that write, those that
  create images or those that read text aloud. Only the kinds the provider
  offers appear.
- **Zero data retention**: with Kira Cloud, show only the models that keep no
  data after the answer; the number counts those of the chosen kind. It
  appears when the list has models of both kinds.
- **Sort**: **Recommended** follows the order proposed by the provider;
  **Cheapest** and **Most expensive** order by price (for text, the cost of
  three parts read and one written; for images, the cost of one image; for
  voices, the cost of 1,000 characters read);
  **Most capable** appears when the provider reports a capability index
  measured by independent tests. The chosen order is remembered.
- **Maker**: one button per maker, with the number of its models; **Quick
  choices** gathers the provider's ready-made choices.
- **Show all** clears the filters.

In the list every model shows its maker and price beside its name; with Kira
Cloud also how long whoever runs it may keep the data, in the catalog's words
("Zero data retention", "No zero data retention (up to 30 days)", "Not
declared"). The same words are on the cards of the **Models** page, with
their explanation under the filters, and on the line under the composer for
the model in use: hovering over it shows the explanation. The model in use
always stays listed, even when the filters would hide it. On the
**Models** page the cards are grouped by maker, or shown as a single ranking
when you choose an order by price or capability. The aids do not appear for
short lists.

The page shows up to 40 cards at a time. Select **Show more models** to
display the next group. Search and filters apply to the entire available
catalog, including cards you haven't opened yet.

![The Provider, model and reasoning window open above the composer](../images/model-popover-en.png)

![The Models page with search, filters by kind and maker, and grouped cards; the account, models and prices are examples](../images/model-filters-en.png)

### The composer's + menu

**+** opens a menu above the field. At the top, **Add to the message**:
**Attach files or images**, **Project files** (like typing `@`) and **Capture
active window**. Then **Tools**: **Built-in browser**, **Canvas**, **Studio**
(when installed), **Project memory**, **Questions** (with the number of
expected answers), **Knowledge and tools** and **Team**. **More** opens a
second page with **Usage and costs**, **Context and memory**, **Project
artifacts**, **Project queue**, **Automations and triggers**, **Soul** (or the
name of the identity in use), **Web settings**, **Kira Spotlight**, **More chat
actions…** (the **Quick actions**, **Ctrl+Shift+P**) and **Labels next to
icons**, which shows the names next to the composer's icons and remembers the
choice (also in **Settings → Work** and in the **View** menu). **Esc** or a
click outside closes the menu; **Back** returns to the first page. The tools
stay reachable even with the browser shown beside the chat.

### The panels on the right

Knowledge, Context, Memory, Usage, Research, Files, Resume, Soul and the Team
details open in a panel to the right of the conversation. At the top of the
panel a row of tabs — **Research**, **Soul**, **Context**, **Memory**,
**Knowledge**, **Usage**, **Files**, **Resume** — lets you switch from one
panel to another without going back to the chat. In wide windows the chat
shrinks; in narrow ones the panel overlays it. In the panel title you find
**Expand panel**, **Show beside chat** and **Close panel**; **Esc** closes. A
click on the chat does not close the panel.

The message draft, the attachments and the browser remain intact while you
consult the panels: switching panels does not close the open pages nor
automatically returns control of the browser. The Knowledge, Research and
Context panels keep selection and drafts for the same project or the same
chat; another project shows separate data.

### The Models page

In **Models** every model is a card with the literal identifier, the tools
declaration, the size when the provider reports it and the declared reasoning
levels; the selected card is outlined in the accent color. The raw data
returned by the provider stays under **Provider data**, collapsed until you
open it. No value is invented: what the provider does not say remains unknown.

### The folder and file chooser

**Browse…** in a new project, **Attach** in the composer and **Export** for
chats and memory open the same Kira chooser, with the interface theme and fonts.

- **Path**: back and forward (**Alt+←** and **Alt+→**), parent folder
  (**Backspace**) and the path as segments you can click. With **Ctrl+L** or the
  pencil you type or paste a path, also a Windows (`C:\…`) or WSL network
  (`\\wsl.localhost\…`) one; the path of a file opens its folder with the file
  selected.
- **Places**: Home and, when they exist, Desktop, Documents and Downloads; the
  folders of Kira projects; recently used folders; on WSL the Windows drives;
  the root. Every chooser starts again from the last folder confirmed for the
  same use.
- **List**: folders first, sortable by name, date or size with a click on the
  header. **Search this folder** filters by name, **Ctrl+H** shows hidden files
  and typing the first letters of a name selects it. Double click or **Enter**
  opens a folder or chooses a file; with **Attach**, **Ctrl** and **Shift**
  extend the selection and **Ctrl+A** selects all files.
- **Details**: type, size or number of items, date, permissions and path, with a
  thumbnail of images and the first lines of text files. The details button
  hides the panel, and it does not appear in narrow windows.
- **Actions**, also from the right-click menu: **New folder** (**Ctrl+Shift+N**),
  **Rename** (**F2**), **Copy path** (**Ctrl+C**), **Open in the file manager**
  or with the default app (according to **Open files with**) and **Refresh**
  (**F5**). Renaming never replaces an existing item and the chooser does not
  delete files.
- **Saving**: choose the folder and the name; the extension is added when
  missing and Kira asks for confirmation before replacing an existing file.

You can drag a folder or a file into the window to open its location. Slow
folders, such as Windows drives under WSL, load without blocking the interface;
at most 5,000 items are shown.

### Theme and reading column

The Kira theme is a warm graphite with an amber accent in dark mode and an
ivory background in light mode; the Neutral and Warm presets, custom colors and
fonts of your choice are also available. The conversation uses a centered
reading column by default: to occupy the whole width enable full width in
**Settings → Appearance**. Your messages are right-aligned with a limited
width; Kira's responses show the mascot. All the options are in
[Appearance and language](APPEARANCE_AND_LANGUAGE.md).

### Status indicators

Dots and symbols accompany every operation and every request:

| Color | Meaning |
| --- | --- |
| Pulsing theme accent color (amber in the Kira theme) | Activity in progress |
| Green with check mark | Operation confirmed by the service |
| Red | Recorded error |
| Amber | Waiting, paused or uncertain outcome |
| Gray | Queued, cancelled or unknown status |

The labels remain readable even without telling the colors apart. In the Kira
theme an activity in progress and a wait have similar tints: the pulsing, the
symbol and the label tell them apart. Green concerns the recorded outcome of
the operation: it does not certify that the goal was reached. If a request
finishes but a tool failed, Kira shows **Request finished** and the number of
failed operations. The Team has its own status (for example **Paused** in
amber) independent of the chat's. Only an activity that is really in progress
pulses; the pulsing stops when the window is hidden, when animations are
reduced (**Reduce motion** in **Settings → Appearance**) or when the row leaves
the view.

### The activity line and elapsed time

While Kira works, between the conversation and the composer a line shows the
mascot, the work status (**Thinking…**, **Responding…**, **Running tools…**,
**Compacting…**), the elapsed time, **Details** and **Stop**. While an
operation is in progress the line names it as the chat shows it: "Running:
pytest -q", "Reading: …", "Writing: …", "Searching: …" or "In progress: …";
**Running tools…** remains for operations with no command or object to name.
The line also stays when something needs attention (a wait, an error, failed
operations) and disappears when the work is over: the final state and the
duration stay in the header of Kira's response ("Kira · 00:04 · complete"), and
the **Details** icon among the response's actions, or a click on the state,
opens the recorded data of that run. **Thinking…** is a conventional waiting
label, not a trace of the reasoning. The time runs from the recording of the
request and is not an estimate of the time needed to finish it; the counter
stops when the window is hidden or minimized.

### The work panel

The last icon of the top bar opens the **work panel** beside the chat;
**Ctrl+Shift+D** and **View → Show work panel** also open and close it. It
starts closed and Kira remembers whether you keep it open (the same choice is in
**Settings → Work → Show the work panel**). When the window is narrow the panel
opens over the chat instead of beside it. **Esc** or the **×** at the top close
it; with the keyboard, **Tab** and the arrow keys move between the tabs.

- **Session**: provider, model and reasoning level, with **Change model or
  level** and the **Model capabilities**; with Ollama also **Requested
  context** and **Model internal reasoning**. Then the **Context used** (with
  **Context and memory** and **Context supplied by Kira**), the **Costs** of
  this chat and, with Kira Cloud, the monthly quota and today's Kira Eco (or
  the balance, with a service that still counts in credit; with **Usage and
  costs**),
  the **Queued requests** and the chat's **Permissions** (with **Project
  queue** and **Project memory and permissions**), and finally the project
  folder with **Open folder**.
- **Files**: the files Kira read or changed in this chat. A click shows the
  operation in the conversation, the icon beside it opens the file. Below you
  find the project artifacts and **All project artifacts**.
- **Activity**: the summary and Kira's latest actions in this chat, each with
  its outcome; commands are shown as in the chat, the real command with the
  model's description above it when there is one. A click shows the operation
  in the conversation with its details open; **Recorded project activity**
  opens the [Activity](#activity) page.

The panel only shows what Kira has recorded: closing it interrupts nothing and
does not change the chat.

## Writing requests

This section and the next describe the daily cycle: write, send, read. The
details of every chat command are in [Chat and tools](CHAT_AND_TOOLS.md).

### The four modes

The mode chip concerns the next request:

| Mode | What it does |
| --- | --- |
| **Execute** | Carries out the request with the project permissions. |
| **Plan** | Analyzes and proposes a plan, read only. |
| **Review** | Looks for concrete problems in the project, read only, without modifying files. |
| **Recap** | Produces a readable summary of the conversation, read only. |

The read-only modes do not change the project's saved permissions. To apply a
plan choose **Execute** and send a new explicit request. Codex's final plan
appears in the conversation as a formatted response even when it arrives as a
native plan. **Recap** produces a readable response: it does not replace
context compaction (see [Context and memory](#context-and-memory)).

### Send, Queue, Send guidance and Stop

- **Send** (**Ctrl+Enter**) starts a request in the selected chat when no work
  is in progress.
- While a turn is active in the same chat, the button becomes
  **Send guidance**: the text is added to the work in progress without
  stopping the tool already started. Guidance is text only, up to 32,000
  bytes; attachments require a separate request. With Direct OpenAI, OpenAI API, Google
  Cloud, Kira Cloud, DeepSeek Account, Ollama and OpenRouter with your own key the guidance enters the next
  call to the model, after the current response or tool; with Codex Kira uses
  its own delivery to the active turn, when available. With DeepSeek Web and
  Claude Code guidance is not available: use **Queue**. Operations of a group
  not yet started may be postponed to take the correction into account. The chat
  distinguishes waiting, sending, confirmed receipt and outcome to verify: the
  provider's confirmation does not prove that the model has already applied the
  guidance, so check the response and the receipts. Model, reasoning and
  permissions of the turn remain those chosen at the start.
- **Queue** appears while work is in progress and saves a separate request for
  a later turn. If another chat is working, the message stays addressed to the
  selected chat and does not modify the other's work.
- **Stop** asks the service to cancel the current turn of the selected chat
  and waits for the outcome; to stop another chat's work, open that chat.
  Asking for the interruption is not proof that it happened: watch the status.
  **Stop** also pauses the continuations of an autonomous goal and cancels the
  automatic responses on Team results still pending for that chat.

Before sending, Kira privately keeps the identity of the chat's requests
(sends, queue, guidance, branches, provider switches, goals, compactions,
context notes, Team messages and resumes from the chat) and of the changes to
Soul, Research and project tools: reopening the window or switching chats does
not turn them into new operations and an uncertain outcome is not repeated
automatically. Team commands and native launches keep their identity only while
the window is open: after a restart, check **Activity** or the Team view before
repeating them. If you really want to proceed with a distinct request after an
uncertain outcome, first check chat, queue and **Activity**; **Manage chat →
Allow new separate requests…** asks for confirmation, sends nothing and
enables a new request that might duplicate a previous effect.

### Having a text read aloud

With **Kira Cloud** you can choose a **voice model** in the chat (**Audio**
filter, wave icon): the message you write is read aloud and the answer is audio
with a player. Under the message the **Voice** bar appears with the model's
controls (voice, language, speed, style directions, **Expressions**,
**Dialogue**), the number of characters, the estimated monthly quota and the
duration; for a long audio Kira asks for confirmation (with a service that
still counts in credit the estimate is in euro and the confirmation comes
above 0.10 € per message). In the player you can play,
pause, resume and **Save as**; if the project allows writing, the file also goes
into `generated_audio/`. All the details are in
[Providers](PROVIDERS.md#voice-text-read-aloud).

### Attaching files and images

Press **Attach** in the composer and choose the files. Images can also be
pasted from the clipboard with **Ctrl+V**, **Shift+Ins** or **Paste**, or
dragged into the window when the system forwards the drag. Each image appears
with a preview, name and dimensions and you can remove it before pressing
**Send**. Preparation is local: the content is transmitted to the provider only
together with the message. You can also send images alone, or queue them with
the text.

Images reach the model as **visual content** with **Codex** (up to four PNGs),
**Direct OpenAI · ChatGPT**, **OpenAI API** (with compatible models), **Google Cloud · Vertex AI**, **Kira Cloud** (only
with the models that declare in the catalog that they accept images), **DeepSeek
Account** (only with the models that declare image support in the catalog),
**DeepSeek Web** (with both of its models), **Claude Code · personal
use** (up to four PNGs) and **OpenRouter with your own key** (only with the models that declare in the catalog that they accept images). With **Ollama**, **Attach**
and paste insert the local path of the file into the message, even for images:
the model receives text, not pixels.

Limits for images as visual content:

| Limit | Value |
| --- | --- |
| Images per message | 4 |
| Accepted formats | PNG, JPEG, WebP, static GIF (animations are refused) |
| Source file | at most 32 MiB; 32 million pixels, 250 million for a JPEG photo |
| After conversion to PNG | 8 MiB per image, 16 MiB per message |

A phone photo converted to PNG often exceeds 8 MiB: Kira reduces it only as
much as needed to fit the limit, and its card says so, for example
“2560 × 1920 · reduced from 4032 × 3024”. The file on your computer never
changes. With several photos in the same message the first may take up to
8 MiB, and each leaves at least 2 MiB to every photo that can still be added:
so four photos always fit the 16 MiB of a message. When an image cannot be
attached, Kira says why under the text field and what to do. HEIC photos of
the iPhone cannot be read: export them as JPEG, or on the iPhone choose
**Settings → Camera → Formats → Most Compatible**.

Images in the draft are saved per chat and found again after a restart. If you
switch to a model without vision while keeping images in the draft, Kira points
it out: choose a compatible model or remove those attachments. A refusal from
the provider is shown without replacing the model. Writing or pasting only a
path remains text: it does not attach the bytes and does not let the model see
the image. Files other than images are inserted as editable references; reading
them requires available tools and permissions, and a reference does not
guarantee that the model understands that type of file.

Kira keeps private PNG copies of the sent images in the `image-attachments/`
folder of its own data; the other attachments may use `attachments/`. The
originals remain unchanged. Removing an attachment from the draft does not
delete already imported files nor the images of sent messages.

**From Windows (WSL):** in File Explorer copy the files with Ctrl+C and paste
them into Kira with Ctrl+V; Kira recognizes the paths accessible in WSL. The
transfer may take a moment: wait for the preview or the reference before
sending. Direct dragging towards the Linux window depends on WSLg: when it does
not arrive, use copy/paste or **Attach**. In the chooser the Windows drives are
among the places (the C: drive is `/mnt/c`).

### File references with `@`

Type `@` in the message (or choose **+ → Project files**) and search for a name: Kira
inserts an editable reference without sending anything. The search covers the
project folder and excludes symbolic links, generated folders, sensitive names
and files ignored by Git when available; if it hits a limit, refine the term. A
reference does not change the permissions and does not guarantee that the model
can read that type of file. **Attach** remains available to explicitly choose
other files.

### Quick actions

**Actions** in the top bar, **More chat actions…** in the **+** menu, **Ctrl+Shift+P**
or the `/` character at the beginning of the message (or after a space) open
**Quick actions**: search for a function by name or description (also with
terms such as `model`, `plan`, `diff`, `queue`) and select it. The actions open
the corresponding panel or prepare a request in the draft: there is no need to
learn commands. **Ctrl+C** keeps copying the text and Tab keeps the normal
navigation between controls.

### Drafts and sent message history

The draft of every chat is saved privately and becomes available again after a
normal close and reopen; each chat keeps its own text and its own attachments.
The drafts file has an overall limit of 2 MiB, at most 100 drafts and 262,144
bytes per text. If a draft does not fit, the **Draft not saved** warning
appears: keep the text before leaving, because Kira does not silently delete
other drafts to make room. The recovery concerns the chat field, not the app's
other temporary editors.

**Sent message history** (from **Quick actions**) searches among the last 200
messages confirmed by the service, across all projects, and shows those of the
current project. **Reuse in draft** inserts the text without sending it. **Clear
local project history** deletes only this reusable list: conversations and
drafts remain. To make room for the drafts Kira may first remove the oldest
entries of this list; the conversation history stays in the database.

## Reading results

### Formatted responses

Responses show bold, italics, headings, lists, tables and code blocks, also in
already saved conversations. To copy a command without the Markdown delimiters,
select it and press **Ctrl+C**; **Copy command** in the block does the same.
A message's actions are icons that appear when you hover over it or reach them
with **Tab**; on Kira's latest response they stay visible. **Copy** copies the
whole response in its original Markdown; **Text** shows the source and
**Formatted** restores the formatted view.

Links open only on click: HTTP/HTTPS pages in the system browser, or documents
present in the project with the application chosen in **Settings → Work →
Open files with**. Scripts and executables must be opened in your editor.
Images in Markdown are shown as descriptions, without downloading anything.
Tool results remain literal text. With **Smart punctuation** (in Appearance)
only the display of prose changes: the text copied with **Copy**, the source
view and the export remain original.

### Receipts and the turn's block

Operations appear as rows connected by a colored thread. Each row shows the
name (**Reading the file**, **Writing the file**, **Searching text**…) with the
path or object, the recorded outcome and a limited preview of any error; a
confirmed operation shows only its tick. A command is shown as it really is, in
the monospaced font: its first line, without the shell wrapper (`bash -lc`,
`sh -c`, `cmd /c`, `powershell -Command`), and "(+N lines)" for a script on
more lines. This holds for Kira's, Codex's and Claude Code's commands. When the
model writes a short description of the command (for example "Runs the tests"),
the row shows it as the title, with the real command always beneath it: the
description is written by the model and is no proof of what the command does.
The full command, wrapper included, stays in the output, in **Copy command**
and in **Data**. A successful row can also carry a notice: for example, with
**Trusted host**, **Ran without the write block: this system does not offer
it.** when the command started with no restriction at all (see
[Permissions and security](PERMISSIONS_AND_SECURITY.md#what-trusted-host-really-restricts)).
Unknown tools keep their literal name. Press the row to open the original
output, **Copy** and **Data**.

Parts the service already hid for safety, for example a key inside a command,
are shown as "••••" in the row, in the error preview, in the work panel and in
the activity line. Only the display changes: **Data**, **Copy command**, the
output, the export and the saved history keep the service's marker
(`[REDACTED]`).

Kira's work in a turn sits in a single **block**, above the answer. While Kira
works, the block's line says for how long and what it has done so far, for
example "Working for 12 min · 32 commands · 3 files read · in progress";
beneath it come the operation in progress ("Running: pytest -q") and, in
italics, the last sentence Kira wrote. At the end of the turn the line says how
long it worked, for example "Worked for 15 min · 37 commands · 5 files read ·
2 files written". The sentences Kira writes between one operation and the next
do not become separate messages: inside the block they are headings, before
the steps they lead to. The final answer stays outside, below the block, and so
do pictures and audio. Your guidance during the turn, Team entries, notices and
approvals stay where they arrived and split the block: the earlier parts only
say what Kira did, for example "Read 2 files · ran 1 command". A Kira reply with
no text, pictures or audio leaves no empty row, not even in reopened chats or
in Teams.

An error does not open the block: the line counts it in red ("1 error",
"2 errors", "1 unconfirmed outcome") and a click opens the block at the first
step that failed. **Details** on the right opens the block, **Hide** closes it
again. Inside a row, a long output first shows a few lines: **Show all** opens
the available text and **Collapse** closes it again; **Copy** always copies the
complete content. For very large outputs use **Export** or the artifacts.
**Data** opens the event details; the files recorded as results are in
**Files** (**Project artifacts**). Not every file created by Codex commands
automatically becomes an artifact: you can also inspect the folder with **Open
folder** in the **Session** tab of the work panel.

Opening a row keeps the reading position and suspends automatic scrolling;
**Latest updates** goes back to the bottom and re-enables it. While you read
earlier messages, new results do not move the view. The chat view is limited to
the last 60 runs and 600 rows (the **History is limited to the latest 60 runs**
notice concerns only the displayed portion, not a deletion): **Export chat as
Markdown** saves everything. The block's counts also include the turn's
operations that already left the view, which can no longer be opened there.
When you open a chat, Kira shows "Loading chat…" and then directly presents the
latest messages.

### Activity

**Activity** in the sidebar gathers the runs of the open project (up to the
500 most recent, excluding those of Team members): for each one the status,
the start time in the computer's time zone, an excerpt of the request, any
error, **Details** (identifiers, request, times in UTC and event information)
and **Open chat**. Every run has its own final status: several **Completed**
rows refer to different requests, not to repeated work.

### The error box

If the last request of the chat fails or is interrupted, a box appears near the
composer with the available reason and a reference to the request; **Details**
shows the complete error and, if the provider supplies them, the HTTP code and
the call identifier. The box reappears when you reopen the chat and is replaced
by the next request; earlier outcomes remain in **Activity**.

A message already present in the conversation has been saved by Kira even if
the call to the provider fails. For example **HTTP 503** indicates that the
provider was not available for that request; the code alone does not say the
precise cause. Kira shows the error without resending the request or changing
model: before retrying, check the actions already performed.

**Send report** opens the exact text of the report (without the text of your
request) and sends it only after **Confirm and send**. The `KIRA-…` receipt
code appears only when the service confirms it saved the report.

### Sending feedback

**Help → Send feedback…** (or **Actions**, Ctrl+Shift+P, "feedback") opens a
two-step window to send the people who build Kira Desktop an idea, a problem or
anything else.

1. **Write.** Choose **Idea**, **Problem** or **Other** and write the message
   (10 to 4,000 characters). The **email for a reply** is optional: we use it
   only to reply to you from info@kiradesktop.com; without an email your
   feedback stays anonymous. **Attach technical details**, off by default,
   adds Kira diagnostics, the provider and model in use and the last chat
   error (without the text of the request). The Kira version, the operating
   system and the installation ID are always sent: without technical details
   the service keeps only an anti-abuse fingerprint of the ID.
2. **Review what will be sent.** You see the exact text that will be sent,
   with personal paths, tokens and keys already removed (`[USER]`,
   `[REDACTED]`) and, in the technical details, emails (`[EMAIL]`). Nothing
   leaves until you press **Confirm and send**. After sending you get an
   `FB-…` code: keep it if you want the feedback deleted.

If sending fails (network, too many sends in a short time, service closed or
unreachable) the text stays in the window and **Try again** sends it again.
The text also stays if you close the window by mistake, while the app is open;
it is never saved to disk. Feedback works with **Anonymous version
statistics** turned off and never counts the installation. The service keeps
it for 90 days; details are in the [privacy
policy](https://kiradesktop.com/en/privacy#app-feedback).

### The reasoning summary

When the provider supplies it (Codex, Direct OpenAI, OpenAI API, Google Cloud · Vertex AI,
Kira Cloud with reasoning models, DeepSeek Web with DeepSeek Reasoner and the
reasoning models of OpenRouter with your own key),
Kira's response shows, under its header, the closed line **› Reasoning** with
the title of the step or the status; a click opens it and shows the summary,
which you can select, with the indication of the provider and of any
incomplete parts, or the note that the provider gave no summary. Each response
carries the reasoning of its own run; until Kira has written the response, the
incoming summary appears above the composer. It is the provider's
public summary: it does not certify that an operation was performed, and
**Thinking…** keeps indicating processing. **Show reasoning summaries** in
**Settings → Work** (or **Hide** in the open line) hides or shows the summaries
without interrupting the work. If
the provider does not send a summary, Kira says so and continues; with Ollama,
DeepSeek Account and Claude Code the summary is not available. For DeepSeek Web
it is the reasoning that the site itself shows.

## Managing chats

### New chat, rename, archive

**+ New chat** (**Ctrl+Shift+N**) opens an empty conversation in the project,
keeping the chosen model and reasoning level. The chat is saved on the first
send and takes its title from the first request; **⋯** next to the name lets
you rename it. Kira remembers the last chat opened for each project.

**Manage chat → Archive chat** hides from the main list an inactive chat with
no queued requests, keeping history and references. In **Archived chats** you
can open or restore it; a chat opened from there can be exported, but it must
be restored before sending new messages. Archived chats do not feed new shared
memory excerpts.

### Continue from here

**Continue from here** creates a new chat that starts from the end of the
conversation or from a completed request chosen in the list; the original
remains available. The new branch does not undo the changes already made to
the files. With Codex branching is native: intermediate points require a
boundary recorded by the provider and for less recent chats only the end may
be available; the earlier context stays with the provider and the branch's
local history starts from the new requests, with **Open original chat** in the
banner to re-read the earlier messages. With the other providers Kira
explicitly copies the recorded textual context, within the declared limits.

### Exporting and copying

**Export chat as Markdown** (also from **⋯** in the top bar) saves the
whole persisted conversation with its receipts, even when the view shows only a
part of it: it includes the guidance added during the work and the partial
outputs kept. Artifact paths remain references, the files are not embedded. The
export of a branch contains what Kira recorded in that branch: for the original
history export the starting chat too. Automatic redaction recognizes only some
forms of sensitive data: always check an export before sharing it. **Copy last
response** copies the text of the last visible completed response;
**Ctrl+Shift+C** copies the conversation. The project memory is saved as JSON
with **Export JSON** in **Project memory and instructions**.

### The queue

**Queue** shows the waiting requests with destination chat, mode and status.
Before they start you can edit their text, move them with the arrows or remove
them. The queue admits up to 64 requests per project, each of at most 8,000
bytes of text.

The queue continues on its own after a completed job. After an error, a
cancellation or a service restart it stays paused: check the outcome and press
**Resume queue**. **Pause queue** prevents new starts and lets the current turn
finish. Closing the window does not stop the service and does not delete the
queue.

### Chat goal and autonomous goal

**Chat goal** (from **Quick actions**) lets you describe the desired result and
save it. While it is active, Kira includes it in the context of new turns and
shows it in a box above the conversation, with **Open** for the controls;
seeing it starts nothing. **Continue with one step** starts a single explicit
request; **Pause goal**, **Resume goal** and **Mark completed** regulate its
status without replacing **Stop** for a turn already started.

To let Kira carry the goal forward on its own, write `/obiettivo` followed by
the desired result (`/obbiettivo` and `/goal` also work) or choose **Start
autonomously** in the panel. Kira proceeds in cycles, keeps a progress summary,
waits for Team results and consults the history when it needs details.
Use **Maximum cycles** in the panel to set a limit before starting. The text
command does not set a limit. `/obiettivo stato`, `/obiettivo pausa` and `/obiettivo riprendi`
show the progress, stop the following cycles and reactivate a stopped goal; the
English forms `status`, `pause` and `resume` work with each of the three command
words, for example `/goal pause`. The command without text opens the controls.
After a restart or an uncertain outcome Kira keeps the progress and asks for an
explicit resume. Completion is an assessment by the model, justified by recorded
results or by a deliverable: it can be wrong. Everything else is in
[Autonomous goals](AUTONOMOUS_GOALS.md).

### Persistent questions

When the model poses a choice with a structured question, Kira opens a
dedicated box: choose an answer or **Other** and write it, then press **Send
answer** when you have completed all the questions. No option is sent on its
own. You can close the box and reopen it with **Questions** or
**Ctrl+Shift+Q**: the question remains available even if new messages scroll
by. Asynchronous questions let the agent continue; blocking ones wait.

Kira distinguishes a **saved**, **forwarding** and **forwarded to the provider**
answer; the last status does not guarantee that the model has already used it.
If the turn ends or the send fails, the question is closed: copy question and
answer into a new turn. Sent questions and answers survive reconnection; free
answers not yet sent stay only in memory and are lost when leaving the app or
switching project. A question written in the text of a response does not
become a form.

## Context and memory

### Project memory

**Project memory** in the **+** menu shows the excerpts Kira takes from the
project's other chats, with the **Use excerpts from this project's other chats**
switch. **Edit project notes** opens **Project memory and instructions** (also
from **Actions → Project permissions**): instructions, project permission
(editable when there is no active work in the project) and an editable JSON
with goal, decisions, questions and next step, shared by all the chats of the
project; **Save** records the changes. The model consults the memory with its
tools when it needs it: it is not attached to every request, while Team
members receive it in full. Keep assumptions and conclusions separate and
point to files, events or other proof: the text you write does not
automatically become a verified conclusion. **Export JSON** saves the memory.

### Excerpts from the other chats

With every request Kira adds short excerpts from the other chats of the same
project, with references: at most five chats and 6,000 additional characters.
Earlier responses are context, not verified facts. Chats from other projects are
not retrieved, nor are new excerpts from archived chats, and the excerpts do not
cross different identities (Soul). You can disable new sends; those already
received by the provider may remain in the conversation. File permissions do not
change.

### Important chat notes

In **Context and memory** you find **Important chat notes**: write a
constraint or a detail and press **Keep note**. Notes are separate from the
model's summary, stay in the initial context of every turn and survive
compaction; **Remove** deletes the note without touching the messages. You can
add or remove notes while no work is running in the project and no requests
are queued. They are available with all providers and do not replace the
project instructions or the shared memory.

### Context and memory: compaction

**Context and memory** (from **+ → More**, from **Manage chat** or from the
**Usage** panel) shows how Kira prepares the context for the model.

With **Direct OpenAI** the mode is **Automatic — maximum available**: Kira uses
the maximum declared by the catalog and reserves space for response and tools.
The box distinguishes **Reported default window** and **Catalog-reported
maximum** (provider values), **Window used by Kira**, **Space reserved for
response and tools** and **Compaction threshold** (values used by Kira), **Last
measured request input** (reported by the provider), **Last context estimate**
and, if available, **Last provider preflight count**. Estimate and count
describe the last available calculation, not the next send. Cached tokens
still occupy context; cumulative totals do not indicate the free space.

With **DeepSeek Account** the mode is **Automatic — Kira compaction**: Kira
estimates the pressure before sending based on the chosen model's context
window, calibrates it with the tokens reported by the provider, keeps the
recent exchanges and uses the selected model to summarize the earlier ones,
without tools. The summary consumes account quota.

With **Google Cloud · Vertex AI**, **Kira Cloud** and **OpenRouter with your own key** no context
is saved between one request and the next: on every request Kira rebuilds the
recent conversation from the recorded history and, if it does not fit the
model's window, shortens tool results and the oldest messages, leaving the
latest ones intact. No summary is produced and the **Context and memory** panel
shows only **Chat notes and sources**.

Before exhausting the budget, even during a job with tools, Kira prepares a
more compact context: it prefers native compaction when the provider supports
it, otherwise a structured summary with the selected model. The activity line
shows **Compacting…**. After a native compaction part of the context may remain
in an internal state readable only by the provider: in that case **Last
context estimate** stays **Not available** and **Last visible content
estimate** appears. If the response of the native compaction is not usable,
Kira shows **Recovering context** and attempts a summary with the same model;
if that fails too, the earlier context remains available and the error is
reported. No command is repeated to rebuild the result.

With Direct OpenAI, OpenAI API and DeepSeek Account, **Compact now** starts an explicit
compaction with the chat idle (finish the work and complete or remove the
queued requests); with the other providers the button does not appear. It may use plan resources and add
waiting time; it does not modify files. Closing the panel does not cancel the
operation. For **Codex**, **Manage chat → Compact context** asks the provider to
compact its conversation, with confirmation and the chat idle; Kira keeps its
own history. If Codex reports a native goal of its own still open, Kira may
refuse resume or compaction. None of these operations promises a quantity of
tokens saved.

**Automatically generated memory** lists decisions, constraints, results and
open questions kept by the compaction; every entry is a statement by the
model. **Read source** opens the original passage, page by page. During a
request the assistant can search and re-read sources of the same chat; it is
not guaranteed to recall every piece of data on its own, so you can tell it
which decision to check or save a constraint in the notes. The original history
always remains exportable. More in [Context and
memory](CONTEXT_AND_MEMORY.md).

### Context supplied by Kira

**Context supplied by Kira** (in the work panel, **Session** tab, or
**Supplied context** in
**Project memory and instructions**) shows what Kira actually added to the
last run: project instructions, Soul, notes, excerpts, goal and the list of
sources the model can consult, such as the project memory. The provider may
use other internal context that is not visible; this view does not expose the
model's private reasoning.

### Ollama: requested context and internal reasoning

Ollama receives a recent, limited window of the chat, with an indication of the
omitted content; a model with verified tools can retrieve the rest. In the work
panel, **Session** tab, **Requested context** lets you choose for this chat
**Ollama default** or **32K**, **128K** or **256K**: larger windows consume
more memory and can slow the model down, and the available RAM/VRAM may prevent
loading the highest values. In the same tab you also choose the **Model
internal reasoning** (default, off or on); Kira does not show the model's
internal text. With internal reasoning on and a long history Ollama can take a
few minutes before sending data: Kira waits up to ten minutes between one
update and the next before interrupting, a limit on the wait, not on the total
duration.

## Providers at a glance

| Provider | Browser and Kira's Computer | Attached images | Teams | Autonomous goals | Reasoning summary |
| --- | --- | --- | --- | --- | --- |
| **Ollama** | Yes (tools verified on first use; screenshots and Computer only with a model that accepts images) | No (paths as text) | Yes | Yes | No |
| **Kira Local** (preview) | Yes (tools verified on first use) | Only models with an image projector | No | Yes | Yes, if the model sends it |
| **Codex** | Yes | Yes (up to 4 PNGs) | Yes | Yes | Yes |
| **Direct OpenAI · ChatGPT** | Yes | Yes (up to 4) | Yes | Yes | Yes |
| **OpenAI API** | Yes, Computer with vision | Up to 4 with compatible models | Yes | Yes | If the model provides it |
| **Google Cloud · Vertex AI** | Yes | Yes (up to 4) | Yes | Yes | Yes |
| **Kira Cloud** | Yes (screenshots and Computer with models that accept images) | Yes, only models that accept images (up to 4) | Yes | Yes | Yes, with models that expose reasoning |
| **DeepSeek Account** (experimental) | Yes | Yes, vision models only | Yes | Yes | No |
| **DeepSeek Web** (experimental) | Browser yes, Computer no | Yes | No | No | Yes, with DeepSeek Reasoner |
| **Claude Code · personal use** (experimental) | Yes | Yes (up to 4 PNGs) | No | Yes | No |
| **OpenRouter with your own key** | Yes (screenshots and Computer with models that accept images) | Yes, vision models only (up to 4) | Yes | Yes | Yes, with models that expose reasoning |

Record proposals for the Research registry are available with all providers,
with tools enabled. The complete details are in [Providers](PROVIDERS.md).

**Ollama.** You need an already configured server with an installed model. The
default value is `http://127.0.0.1:11434`, relative to the system where Kira
runs; a remote endpoint must be chosen explicitly in **Settings → Connections
→ Ollama endpoint** and will receive the context sent. Kira does not download
weights. Tools are verified on first use: models that do not declare them
remain available for conversation only. When tools are enabled, Ollama receives
files, commands according to the permissions, questions, history, knowledge,
project research, goals, browser and teams; Kira instructs it to carry out the
next step with a tool instead of announcing it, but the call remains a decision
of the model.

**Kira Local (preview).** Off by default: turn it on in **Settings →
Connections → Kira Local (preview)**, and only then does it appear in the model
selector. It uses the models Ollama has already downloaded, without copying
them and even with Ollama stopped, and runs them with llama-server on the GPU.
On the first message it downloads the llama.cpp engine from GitHub into the
Kira profile (about 770 MB with an NVIDIA GPU, 40 MB with Vulkan, 25 MB without
a GPU) and the chat shows the progress: **Stop** cancels. llama-server stops
after 10 minutes without requests (changed in the same panel), with **Stop
now** and when Kira closes. Everything stays on this computer; the only
internet access is the engine download. Details, including the disk space of
the model links, are in [Providers](PROVIDERS.md#kira-local-preview).

**Codex.** In **Models → Codex → Sign in with Codex** complete the login in the
browser, then **Refresh**. Codex must be installed separately: the package
includes neither the runtime nor an account, and Kira does not import its
authentication files. If the command is not found, set the absolute path in
**Settings → Connections → Codex executable**. Codex uses its own native
tools, its own sandbox and its own compaction; its policies limit writes and
network according to the runtime and do not promise that only the project
folder is readable. The session configuration notice and other routine
provider acknowledgements do not appear in the chat; they remain among the
run's recorded events.

**OpenAI API.** Open **Models → OpenAI API → Enable provider**. Paste your
project key into **OpenAI API key**, click **Save key**, then **Check
connection**. Click **Refresh** to reload the catalog. If your project includes
**GPT-6.3 Astra**, select it with **Use model**. OpenAI bills API requests
separately. See [OpenAI API](PROVIDERS.md#openai-api) to connect using an
environment variable and track usage.

With a dedicated OpenAI API image model you can generate a PNG or edit
using up to four references. Without attachments Kira may resend the last
image generated by that model in the chat to OpenAI. For an independent
request, start a new chat without attachments. A speech model can read up to
4,096 characters into a WAV file with an AI-generated voice. Each submission
may incur charges. See [images and speech with OpenAI API](PROVIDERS.md#images-and-speech-with-openai-api)
for controls, file storage and the limited availability of voice models.

**Direct OpenAI · ChatGPT.** In **Models → OpenAI · ChatGPT** press
**Continue with ChatGPT**, authorize Kira in the
browser and choose a model from your account's catalog. Kira communicates
directly with OpenAI and manages the tool cycle, the questions and the Teams.
Usage shares the limits of the ChatGPT plan and those assigned to the app; Kira
never switches to a paid API key. You can add, select and disconnect several
accounts: each chat stays tied to the account chosen for it. Before changing
sign-in finish the work and empty the queue; if you revoke access in the
browser, cancel it in the account panel too. You can always disconnect Kira
from the ChatGPT settings.

**Google Cloud · Vertex AI.** In **Models → Google Cloud · Vertex AI**
connect a Google account (OAuth with Application
Default Credentials) or a Google Cloud / Vertex AI API key, choose your Google
Cloud project, region and a Gemini or partner model from the catalog. Kira
manages the full tool cycle, attached images, reasoning, the browser, autonomous
goals and Teams.

**Kira Cloud.** The simplest way to have models ready to use: in **Models →
Kira Cloud** press **Sign in or sign up in the browser**, confirm in the
browser and pick a model. If the browser does not open, below the button
there is the sign-in link with **Copy link**: paste it into your browser and
Kira Desktop connects by itself. No API keys are needed; you need a kiradesktop.com account with an
active plan. The panel shows plan, monthly quota as a percentage, **Kira Eco today** (Kira
Eco has free use every day, up to a limit) and limits; in the model choice the
dots say how much each model uses. Models
marked **Creates and edits images** generate images from the chat: describe
the image, or attach one to edit; the result appears in the answer and, when
the project allows writing, is saved in `generated_images/`. **Edit**, under
a created image or under one of your photos (in the composer or in a sent
message), opens the picture editor: describe the change, change the
style, change or erase an area painted with the brush, extend the format;
every edit is a message of the chat and becomes a new version. If Kira
reduced the photo to attach it, the editor starts from the reduced photo: the
edits, the “full resolution” and **Save a copy…** have that size, not the size
of the file on your computer. Details in
[Providers](PROVIDERS.md#kira-cloud) and
[The picture editor](PROVIDERS.md#the-picture-editor).

**OpenRouter with your own key.** In **Models → OpenRouter with your own key**
paste your OpenRouter API key (`sk-or-v1-...`, or set `OPENROUTER_API_KEY`).
Kira stores it privately in `$XDG_CONFIG_HOME/kira/openrouter/account.json`
(`0600` permissions), checks key status and credit usage through `/api/v1/key`,
and fetches the live catalog from `/api/v1/models` (you can also add custom
model IDs or variants such as `:free`, `:nitro`, `:online`). For each model Kira
automatically adapts the context window (`context_length`), completion budget
(`max_completion_tokens`), native tool calls across all Kira tools, multimodal
vision, extended reasoning (`reasoning`) and automatic prompt caching for
supported models. With free models (`:free`) it applies an anti-stall timeout
when upstream sends only keep-alive comments without tokens and automatically
falls back to `openrouter/free` or an alternative free model so the turn does
not hang.

**DeepSeek Account (experimental).** In **Models → DeepSeek Account** press
**Sign in with DeepSeek**: Kira opens the system browser and keeps the grant in
the local profile. Read the notice in the panel: the flow may create a managed
key on the platform that the local logout might not revoke.
**Disconnect from Kira** deletes the local grant and asks the platform to end
the session without waiting for confirmation; it does not open the site's
logout, so sign out of the site too if needed. Alternatively
**Use DeeperSeeker** connects a DeeperSeeker proxy instance (an HTTPS address,
or plain HTTP only on this computer, for example `http://127.0.0.1:4000`, and
an API key, saved and no longer shown); the proxy must already be running. To
go back to the account, clear **Use DeeperSeeker** and press
**Disable DeeperSeeker**; the saved key stays in the profile. The provider uses
Kira's tools with the same permission and approval checks.

**DeepSeek Web (experimental).** In **Models** paste the `userToken` into the
**DeepSeek Web · direct access** panel: Kira keeps it in the private profile
and verifies the session with `chat.deepseek.com`. Then choose **DeepSeek Web**
as provider and one of the models **DeepSeek V4 Flash (web)** or **DeepSeek
Reasoner (web)**. Kira mediates textual tools for browser and web search,
project, files and commands; every call respects mode, permissions and
approvals. The same remote session is reused between the messages of the chat;
if the service was interrupted during a turn, on continuation Kira restarts
from the last confirmed message and passes the model an excerpt of request and
results, without repeating the tools. **Remove web token** disconnects it.
When DeepSeek no longer accepts the token, Kira forgets it and shows "DeepSeek
web token expired: connect it again": paste a new `userToken`.

**Claude Code · personal use (experimental).** It is not included in any Kira
package: from source you enable it with
`uv sync --frozen --extra claude-code` (a `uv sync` without the extra removes
it), on the native Windows installation with the procedure in
[Providers](PROVIDERS.md#claude-code--personal-use-experimental). Kira uses
the sign-in already done in Claude Code: it neither reads nor stores the
credentials and has no sign-in button of its own. If the model list that Claude Code is not connected, run `claude` in a terminal, use `/login`
and then **Refresh**. Use it only for your own work. The project
permissions decide the tools; Kira blocks paths outside the project (except
with **Full access**) and shows Claude Code's actions with the same labels as
the other providers, with the native name in the original data. Background
commands are not available: Claude Code closes at the end of each run, so a
command must finish within its time limit. Claude Code's automatic memory is
disabled: memory is managed by Kira.

### Changing provider or model in the same chat

From the model chip you can change model and reasoning level without creating
another chat, when no work is running in the project: it applies from the next
request; history, draft and the provider's conversation reference remain
(DeepSeek Web, however, opens a new remote chat when the model changes). The
reasoning is kept if the new model supports it, otherwise it goes back to the
provider's default value.

To change provider, choose the new one in the same window: Kira shows model,
reasoning and, for Direct OpenAI, the account, and asks **Continue in this
chat**. It offers again the last choices saved for that provider; the first time
you must choose a model and no model is substituted if the saved one is not
available. The switch keeps title, history, text and images of the draft and
starts nothing. Kira prepares the portable context for the new provider within
declared limits, without transferring the hidden internal state of the previous
model; going back to Codex the hand-over is prepared again. Wait for the work to
finish and complete or remove the queued requests before switching.

### Usage and resources

The context ring (or **+ → More → Usage and costs**) opens **Usage and resources**: last request,
conversation totals, context capacity and observed RAM/GPU resources. The
usage shown is the provider's last report, not an invented total across
sessions; a missing value stays **Not available** and zero appears only when it
is reported. The context capacity is not a measure of the remaining tokens and
the computer's resources do not indicate the consumption of a remote model.
**Original data** shows the JSON.

**Chat thresholds.** You can choose a token threshold and a USD cost threshold.
Kira saves them with the chat and keeps them when you switch providers. Teams
created from the setup form copy the chat thresholds at launch. Each team tracks
its own usage separately. Later changes in the chat leave existing teams unchanged.

Before starting an automation, Kira checks the usage recorded in the chat.
Reaching either threshold pauses the automation. Raise the threshold or choose
**Unlimited**, then enable the automation again. Teams check their own budgets
between rounds. Manual messages remain available and ongoing work can exceed
the threshold. Kira uses reported USD charges per request and estimates from
list prices when charges are unavailable. Missing usage reports can leave
totals incomplete.

Cron schedules use UTC. Restarting the service in the same minute preserves
the record of a launch already made for that occurrence.

**Account usage** (from **Usage** or **Manage usage**) shows the data of the
selected provider; the selector is for consulting and does not change the
chat's provider. For **Codex**: remaining percentages, period, reset date and
credits, with the date of the reading and **Refresh**. For **Direct OpenAI**:
the chat's account and the locally recorded tokens; the connection does not
expose quotas, so **Open ChatGPT** goes to the plan page and **Copy link**
copies its address (check that the browser is signed in to the same account).
For **OpenAI API** you can see local usage and, when available, the estimated
token cost. Choose **OpenAI usage** to check your project charges.
For **Google Cloud** and **OpenRouter with your own key**: the tokens recorded
for input, output,
cache and reasoning with the USD cost estimate (for OpenRouter also derived from
dynamic model pricing and the credit/usage summary returned by `/api/v1/key` in
the configuration panel). For **Kira Cloud**: the plan, the **Monthly quota**
and **Kira Eco today** as percentages, with the renewal date, read from your
Kira account (with a service that still counts in credit, the monthly credit
and the extra credits with the remaining amounts); from a Kira Cloud chat the panel already opens on this
entry.
For **Claude Code**: the session window (5 hours) and the weekly one with the
remaining percentage, reset time and extra usage, as Claude Code communicates
them during runs; without a recent turn the measure remains that of the last
run. Below the chat a line summarizes the share already used,
**Claude plan · session X% · week Y%**, with **Details**; **Open claude.ai**
goes to the usage page.

## Integrated browser and Kira's Computer

Kira includes an isolated browser that the model can use for web search,
reading pages and, with **Kira's Computer**, visual control with mouse and
keyboard. The browser is available with all providers, Codex included; with
DeepSeek Web only the Computer is missing. The complete guide, including
passkeys and WSL, is in [Browser and Computer](BROWSER_AND_COMPUTER.md).

### Preparation

Run once, with the same profile as the app:

```sh
kira-desktop browser-install
```

(from source `uv run kira-desktop browser-install`). Kira downloads a dedicated
Chromium engine; from source the Linux packages `xvfb` and `libxtst6` are also
needed, which the native packages declare among their dependencies. On the
native Windows installation this step is not needed: the engine is downloaded
by itself the first time a chat opens the browser.

### Opening the browser

Choose **+ → Built-in browser**: the browser appears beside the conversation,
with tabs, address bar, back, forward and reload. Type a full address or a
domain such as `google.com` and press Enter (without a protocol HTTPS is used).
You can widen the panel by dragging the divider or with **Expand browser**; in
narrow windows you alternate between browser and chat without losing the
draft. The **⚙** icon opens the chat's web options. The agent can open the
browser on its own when needed: a request such as "read this link" is enough. A
network ban in the project instructions continues to apply.

With Direct OpenAI and OpenAI API the chat tools must be enabled and in the web options you
choose the search hosted by OpenAI among **Live access**, **Indexed content**
and **Search disabled** (it depends on the model and the account; a refusal is
shown without changing model). With OpenAI API, hosted search is off by
default and may incur extra charges. With the other providers search uses
`browser.search`, which opens Google's results in Kira's isolated browser.
Sources appear as links in the responses and the operations in **Activity**;
if the provider confirms a web operation without reporting its details, Kira
leaves them unavailable. Sources are not invented.

### Consent to actions

The agent can read text and structure, search within the page, scroll and
capture an image on its own. Clicks and typing require **Execute**, a project
with write permission and your consent: **Allow once** authorizes the single
action, **Always allow in this chat** all those of the chat. The same choice is
in **⚙ → Always allow the agent's actions in this chat**, is saved immediately
even during the work, covers browser and Kira's Computer and the browser bar
shows **actions allowed**. The consent remains after a restart and does not
extend to other chats; if you change provider or account or create a branch,
Kira asks again for each action. Disabling it does not undo actions already
performed. Manual login, passkeys and project commands keep their own
confirmations.

### Take control and manual login

**Take control** gives you mouse and keyboard in the **Full browser** view
(which also includes Chromium's dialogs); the agent's actions wait with
**Waiting for browser · your control**. **Return to Kira** lets it continue;
**Stop** interrupts the request. Kira neither takes the browser back nor
repeats operations on its own. What you type in the browser does not enter the
draft.

The default profile is temporary and separate from your personal browser; page
and tabs remain open between the messages of the same chat. To sign in to a
site, ask Kira for a **manual login**: enter passwords and codes directly in
the site inside the panel and press **Done**; **Keep control** leaves the
browser to you. Do not write credentials in the chat. To keep the sign-in even
after closing the browser, first enable **Keep the browser profile for this
chat** in the web options: the profile is distinct per chat, account and
provider, and the chat uses it again whenever it returns to that provider and
account. Disabling retention does not delete the profile already saved: it
remains available if you enable it again. Session-only cookies may still
disappear on close.

### Closing and limits

The end of a turn leaves the browser open. Hiding the panel or minimizing Kira
only suspends the update of the view; **×** and **Close browser** really end
the Chromium session and invalidate pending actions. You can also ask Kira to
close it (`browser.close`, limited to this chat's browser). When Kira's last
window disconnects, the service closes the inactive browsers.

Pages must be reachable via HTTP/HTTPS: local addresses, file uploads and
automatic downloads are not available. Some sites require manual intervention
or block automation: Kira cannot guarantee that a site accepts automation and
must point out the observed obstacle. Form fields are excluded from readings
and masked in the screenshots meant for the model; continuous updates of the
view are neither sent to the model nor saved. Profiles with sign-ins and
screenshots must be included in the data backup. Close the browser before an
update.

### Kira's Computer

With **Kira's Computer** the model observes a screenshot of the browser,
decides where to act (click, double click, drag, scroll, keyboard) and checks
the result with a new screenshot. It requires tools enabled, the chat's
browser, **Execute**, write permission and the consent described above. If the
page changes while the model decides, the action on the old screenshot is
refused and the model must observe again; unconfirmed operations are not
repeated. Each request has at most 32 visual cycles; the original images
remain in the private artifacts and the model keeps the two most recent ones.
With Kira Cloud, OpenAI API, Ollama and OpenRouter with your own key a model that accepts images is needed;
with DeepSeek Web the Computer is not available.

## Agent teams

Under **Collaboration**, select an agent to filter assignments. Arrows link
agents whose tasks depend on one another in the same round. **All agents**
clears the filter. **Message** opens a draft addressed to the agent. You
decide when to send it.

A **Team** makes several agents work together on a goal: a coordinator assigns
tasks, the members carry them out and write to each other through a message
box managed by Kira. Independent analyses proceed in parallel; file changes
are made by one member at a time. Roles indicate responsibilities, but the
effective permissions remain those of the project and a reader always uses
read only. It works with Codex, Direct OpenAI, OpenAI API, Google Cloud, Kira Cloud,
Ollama, DeepSeek Account and OpenRouter with your own key; the details are in [Teams](TEAMS.md).

### From the Team view

Open a project and switch to **Team** in the sidebar. Write the goal and
choose: **Set up manually** (total number, with name, specialization,
instructions and access of every member; the coordinator is included) or
**Let Kira organize** (maximum number; the coordinator examines the project,
proposes the tasks and starts the team). All the members use the model and
reasoning chosen for the team. The total goes from 1 to 12 members with at
most 8 simultaneous tasks; the default coordination limit is 3 cycles (0 = no
limit) and reaching it pauses the team while keeping the outcomes.
**Start team** starts the team: a configuration that is not started is not
saved.

The coordinator must assign concrete tasks before the members start; a message
in the box alone does not start work. Kira does not conclude a multi-member
Team without recorded outcomes from the collaborators: if the coordinator
closes too early, Kira asks for a correction of the plan within the cycle limit
and, if that is not enough, pauses the Team with a reason. A Team concluded
without recorded member outcomes is flagged **Conclusion needs review**.

### From the chat

With Codex, Direct OpenAI, OpenAI API, Google Cloud, Kira Cloud, Ollama, DeepSeek Account
or OpenRouter with your own key and tools enabled you can ask for a Team directly in the chat
(with Kira Cloud, OpenAI API, Ollama and OpenRouter with your own key the model must support tools), for
example: "Organize a team of
three members: a coordinator, a test analyst and an independent reviewer, read
only". Claude Code and DeepSeek Web do not run Teams, so their chats cannot
request one. The team inherits the chat's model, reasoning and permissions and
receives goal, deliverable, decisions and references to the proof, not the whole
history. The assistant records the delegation, the turn ends, the team starts
and the chat shows the progress with a **TEAM** card. At the end, for Teams
started or resumed from the chat, Kira answers on its own in the conversation
distinguishing the completed tasks from the verification of the goal; it starts
no other Teams and the queued requests take precedence. **Plan**, **Review** and
**Recap** do not start delegations.

### Conversing during the Team

While the Team works you can talk to Kira in the chat: **Read-only
conversation** appears. File changes stay with the Team and browser actions
are suspended; use **Queue** for a new task that requires changes. You can send
guidance to the coordinator from the Team view. A recorded message does not
prove that an agent has read it. In **Team → Run details** you read the events
in order with **Readable view** and **Original JSON**, **Copy JSON**, **A− /
A+** for the text and **− / +** to expand an event.

### Stopping, resuming and the cycle limit

**Stop team** asks for all the tasks to be halted: wait for the confirmation.
Closing the window lets the service keep working; shutting down WSL or the
system can interrupt it. After an interruption Kira shows the preserved state
and asks for an explicit continuation: **Resume** in the Team view,
**Resume team** or **Continue team** in the chat's **Team** panel, or the
sentence "Resume the Team using the previous results". The resume keeps model,
reasoning, account, constraints and results and does not repeat operations
with an uncertain outcome; duplicate requests do not create copies. A change
of model, account, permissions or an archived chat prevents an automatic
resume. The **Rounds on resume · 0 = unlimited** field lets you change the
cycle limit for the continuation (also with "Resume this Team with cycle limit
0"); with zero the protections against lack of progress and uncertain outcomes
remain active.

## Project research

**Research** in the top bar opens a registry for the project's goals,
hypotheses, experiments, observations, decisions and open questions. It does
not run experiments: it helps to keep and evaluate what you know. The **What
we know**, **Evidence and attempts** and **Next step** views organize the
records; **Proposals** gathers those suggested by the assistant (**Accept**
accepts them as they are, **Open record** opens them for editing). You can
search for a word in the registry without starting a model.

With **New record** you choose type, title and content; **Link a source**
attaches a run, an event, a result or a recorded artifact (**Read original**
shows the literal content); in **Scope, criteria and dependencies** you state
conditions and evaluation criterion; **Supported by sources** and
**Contradicted by sources** are human assessments that require scope,
criterion and at least one source. **Save record** creates a revision; the
earlier ones remain available for consultation. Dependencies on files are
recorded with **Capture file hashes** and checked with **Recheck registered
files**.

Sharing with the chats is disabled at the start: **Share the registry with
project chats** authorizes the assistant to consult the accepted records and the
linked sources with its tools, and **Read shared context** shows a summary of
them; the records are not added to every request. With tools enabled the
assistant can consult the registry and propose records, but not accept its own
proposals. The registry's drafts are separate from the chat draft and survive a
restart. Everything else is in [Research](RESEARCH.md).

## Kira's Soul and Knowledge and tools

### Kira's Soul

Choose **+ → More → Soul** or open **Settings → Work → My Kiras**. Describe an
identity with name, philosophy and way of collaborating, press **Create
identity** (then **Save identity** for changes) and **Use in this chat**. You
can have several Kiras, for example one for study and one for design; in a new
chat choose the identity with **Use in the new chat** before the first message,
and the choice remains even if you close and reopen the window. The short core
(up to 1,200 UTF-8 bytes) is given to the model on every turn, even after
compaction; the more extensive memories are searched when needed. A specific
request always prevails over general preferences.

Choose how it should evolve: **Manual** (you edit identity and preferences
yourself), **Suggestions** (Kira proposes lessons that you read in **What it
learned** and decide with **Keep**, **Keep across all projects** or **Dismiss**)
or **Adaptive** (it applies explicit preferences on its own). In Adaptive mode a
message made only of

```text
/anima preferenza tono=naturale e diretto dettaglio=sintetico
```

updates one or more preferences at once (and automatically binds the active Soul
if the chat does not have one yet); the keys are `tono`, `dettaglio`,
`collaborazione` and `lingua` (the English names `tone`, `detail`,
`collaboration` and `language` also work). You can also create and immediately
bind a new identity from the chat with `/anima crea nome=... nucleo=...
modalita=adattiva tono=...` or by asking the model to create one for you. In
Suggestions `/anima preferenza` produces a proposal; in Manual it does nothing.
Free text never becomes a rule on its own.
**Helpful / Not helpful** influences the order of the memories; **Forget**
excludes a lesson; **Evolution** shows the revisions and lets you restore one.
**Copy profile**, **Import profile** and **Duplicate** transfer core and
preferences without memories; **Archive** deactivates a Kira while keeping its
data. To change identity in an existing chat, finish the work and pause any
goal; the change also closes the chat's browser, keeping a retained profile.
Details in [Soul and Knowledge](SOUL_AND_KNOWLEDGE.md).

### Knowledge and tools

**Knowledge and tools** in the sidebar (or **+ → Knowledge and tools**) shows
what Kira knows about its own environment: selected project and chat, model,
reasoning, mode, effective permissions, active jobs, available tools, saved
goal and current request. The search finds guides, original sources of the
chat, project memory and registered tools; consulting them does not start the
model. The project instructions and the important notes stay in the initial
context; guides, reference memory and catalogs are read on request, in limited
pages.

In the **Tools** tab you see the project's tools with revisions, contracts and
recorded tests. You can disable one or add to the draft a request to use or test
it (the button does not send). When a capability is missing, you can ask Kira to
prepare a reusable tool: a Python script that receives and returns JSON.
Registration keeps an exact copy of the code; later changes require a new
revision and new tests. Creating and registering require **Execute** and project
write; testing and running require **Execute** and **Trusted host** or **Full
access**, because the code acts as your user. The tests verify the declared
cases, not every external effect. No dependencies are installed and no
credentials are imported.

## Workspace and native actions

### Resume work

**Resume** in the top bar (**Ctrl+Shift+R**) opens **Resume work**: the last
recorded outcome, the interrupted activities and an editable **Next step** note.
Choose **Folder**, **Terminal** and **Editor**, press **Save changes** and then
**Open saved tools**: Dolphin opens the project folder, Konsole starts in that
folder and Kate opens a new session with the same working folder. This action
opens applications without repeating the commands of old runs. Interrupted
operations are never repeated automatically.

### Ctrl+K (Universal Omnibox)

**Ctrl+K** opens the Universal Omnibox with quick category filters (**All**,
**Chats**, **Souls**, **Knowledge**, **Actions**): it searches instantaneously
across all projects, saved chats and messages, Soul identities and accepted
lessons, Research records, Canvas artifacts and native desktop actions, letting
you jump straight to a chat, a Soul or an artifact even in another project with
zero token overhead.

Available actions depend on your system and installed applications.

- **Windows** opens the folder in File Explorer, the project terminal in
  Windows Terminal or PowerShell, and the editor in Visual Studio Code or
  Notepad. It uses your default browser for the web. You can also open Task
  Manager, Settings, Windows Update and backup settings, or capture the
  primary screen and attach the screenshot to the project.
- **Linux** uses Dolphin, Konsole and Kate for the project, Firefox for the
  web, Spectacle for screenshots, KDE Plasma settings, System Monitor,
  Discover and Déjà Dup.
- **macOS** offers Finder and Terminal for the project, your default browser,
  System Settings and Activity Monitor.

Web search opens Google in the browser listed above. Kira reports a missing
application or an unavailable graphical session. “Launch requested” means
Kira sent the request to the application. For limits on native actions see
[Permissions and security](PERMISSIONS_AND_SECURITY.md).

### Reference files and Screenshots

In **Reference files** you link a path relative to the project to a conclusion
and press **Recheck**: Kira tells you whether the file is unchanged, changed,
missing or unreadable. **Update reference** accepts the new version;
**Unlink** removes the reference without touching the file. The comparison
signals when to revisit a conclusion, it does not certify that it is correct.

**Screenshots** explicitly captures the full screen and keeps the file among
the project's proofs (in the `captures/` folder of the data); the list shows
the 100 most recent screenshots and you can open them to check them.

### Opening files

Links to project files and artifacts open with the system's default
application or with **Visual Studio Code**, according to **Settings → Work →
Open files with**. For VS Code the `code` command must be available; if it is
missing, Kira says so instead of trying alternatives.

## Settings

When signed in, the expanded sidebar at comfortable density shows monthly
and daily Eco usage or remaining credits, depending on your plan. Select the
Kira Cloud card for account details. In short windows and at compact density,
use the account button.

The **Settings** are divided into four sections; unsaved fields remain when
switching from one to another.

![The Settings page](../images/settings-en.png)

### Appearance

**Light**, **Dark** or **Follow system** mode; Aurora, Kira, Neutral or Warm theme;
custom accent, background and text colors (hexadecimal code, **Auto** restores
the theme color); font and style among those installed with separate sizes for
interface (12–18 px), conversation (12–20 px) and code (10–20 px); **Customize
light and dark separately**; animations (**Follow system**, **Always**,
**Never**), sidebar translucency, contrast, conversation width, hand cursor,
**Smart punctuation**; **Copy theme**, **Export theme**, **Import theme** and
**Reset appearance**; **Interface language**. Changes apply immediately, even
during work. Details in [Appearance and language](APPEARANCE_AND_LANGUAGE.md).

### Work

- **My Kiras**: the Soul identities.
- **Conversation**: **Comfortable** or **Compact** density; **Sidebar**
  (**Whole**, **Icons only**, **Hidden**); **Labels next to the tool icons**;
  **Open the model options with the chat**; **Show reasoning summaries**;
  **Show the work panel**; **Show the “Next step” hint**.
- **Window and files**: **When you close the window** (**Kira stays by the
  clock** or **Kira quits completely**); **Notify me when the window is closed**; **Start Kira
  with the computer, by the clock** (off by default); **Open files with**
  (system application, Visual Studio Code or built-in editor). The first three
  rows appear only where there is a notification area: see
  [Kira by the clock](#kira-by-the-clock).
- **New project permissions**: the preselection for future projects.

### Connections

**Ollama endpoint**, **Codex executable**, **Tool timeout (seconds)**, **Tool
round limit (0 = unlimited)**, **Maximum output per run (bytes, up to 16
MiB)**, **Keep the Ollama model loaded after use (minutes, 0 = Ollama
setting)**, **Compact Ollama chats before the context fills up** (on by default)
and **Ollama compaction threshold (% of the context window)** (75 by default, 50
to 95; see [Providers → Ollama](PROVIDERS.md#context-window-and-internal-reasoning)),
**Longest wait without data from a local model (minutes, 0 = no limit)** (30 by
default) and **Maximum length of a local model's answer (tokens, reasoning
included)** (32,768 by default; see
[Providers → Long answers](PROVIDERS.md#long-answers-wait-progress-and-cap)).
These settings apply only with **Save settings** and, while work is in
progress, remain read only until it ends. Output truncations are reported in
the receipts. Cloud provider accounts and keys are configured on the **Models**
page.

Below the provider settings you find **External MCP servers**, where you can
add Model Context Protocol servers over **`stdio`** or **`HTTP / SSE`**, import
an `mcpServers` JSON directly (compatible with Claude Desktop or Cursor),
verify the connection with tool discovery and enable or disable each server
across all chats (`kira.mcp_tools`; see [Soul and
knowledge](SOUL_AND_KNOWLEDGE.md#external-mcp-servers)).


### Local data

**Back up database**, **Refresh resources** (re-reads the observed RAM/GPU),
**Updates** (the **Check for updates at launch and every day** switch, on by
default, the **Check for updates** button and the outcome of the last check),
the list of **Shortcuts** and the installed version. The **Local diagnostics**
button, at the top of the Settings page, shows the filtered diagnostic report
and lets you export it after reading it. To send us an idea or a problem use
**Help → Send feedback…** (see [Sending feedback](#sending-feedback)).

### Interface language

In **Settings → Appearance → Interface language** choose **Italiano** or
**English**: the change is immediate and is remembered. Commands, windows,
statuses and messages of the app are translated; project and chat names,
drafts, instructions, code, paths and model responses remain original, and the
choice does not change the language of the model's responses. New teams
receive initial names and roles in the chosen language; existing ones keep
their own text.

## Closing, restarting, data and backups

### Kira by the clock

When you close the window with the X, Kira stays on with its icon in the
notification area, by the clock: it finishes the answers and carries on
with the queue, the Teams and the goals. On Windows, if you do not see the
icon, it is under the **^** arrow by the clock: you can drag it onto the
taskbar.

- **The first time** you close the window, Kira asks inside the window: **Keep it
  by the clock** or **Quit Kira**. The question appears only once; after
  that the choice is in **Settings → Window and files → When you close the
  window**.
- **A click on the icon** opens the window again. Opening Kira again from the
  Start menu, the shortcut or with `kira-desktop` shows the same window: there
  is one open Kira per profile.
- **The icon's menu** (right click) says in a grey row what Kira is doing:
  **Ready**, or for example **Working in 2 chats · 3 queued** or **Waiting for
  you in 1 chat**. Then come **Open Kira**, **Turn off Kira Local (preview)** (only while
  Kira Local, a preview, is on: it frees the graphics card) and **Quit Kira**.
  The text over the icon says the same.
- **The orange dot** on the icon means Kira is working: an answer, a queued
  request, a Team or a goal.
- **Notices.** With the window closed Kira tells you when an answer is ready
  (**Answer ready**) and when it waits for your approval or your reply (**Kira
  needs you**). The notice names the chat, never the text of the answer; a
  click opens Kira on that chat. Turn them off with **Notify me when the window
  is closed**. On Windows they do not appear while **Do not disturb** is on.
- **Without a notification area** (some Linux desktops, WSLg included) the X
  quits Kira completely, like **Quit Kira**, with the same confirmation if it
  is working. In **Settings** the **When you close the window** row explains
  this.

### Quitting Kira

**Quit Kira** is in the icon's menu and in the **File** menu (**Ctrl+Q**);
**Close window** (**Ctrl+W**) does what the X does. Quit Kira closes
everything: the window, the service, Kira Local (preview), Kira's browser and
the connected tools.

If Kira is working, it asks first:

- **Quit when done** pauses the queue and the goals, accepts no new work,
  waits for the answer to end and then closes everything. Meanwhile Kira stays
  by the clock and the icon's menu says **Closes as soon as it is done**,
  with **Cancel** to change your mind.
- **Stop and quit** stops at once: the answer stops halfway. Queued requests
  stay saved and you find them paused the next time you open Kira.
- **Cancel** leaves everything as it is.

Quitting never hangs: if the service does not close by itself within a few
seconds, Kira closes it anyway.

Shutting down WSL, turning off the computer or a service crash are different
events: on reopening, activities without a certain outcome become
**interrupted** and are not repeated; the queue pauses and a saved goal does
not restart on its own. Check files and results before continuing.

### Starting Kira with the computer

**Settings → Window and files → Start Kira with the computer, by the
clock** (off by default) starts Kira when you sign in to the computer, with
the window closed: you only see the icon. On Windows Kira writes the **Kira
Desktop** entry in your user's startup programs, without administrator rights,
and uninstalling removes it; on Linux it writes
`~/.config/autostart/kira-desktop.desktop`. You can also turn it off from the
system settings (on Windows **Settings → Apps → Startup**). The row appears
only where there is a notification area and can be turned on when Kira is
installed with the installer or the `.deb` package, not when it runs from
source or with a `KIRA_HOME` profile.

### Where the data lives

Project files stay in the folders you chose. Everything else lives in your
user's paths, separate from the app sources. Without `KIRA_HOME` Kira uses the
XDG variables of your environment and, if they are missing or empty, these
paths:

| Content | Default path |
| --- | --- |
| Database `kira.sqlite3`, `artifacts/`, `attachments/`, `image-attachments/`, `captures/`, `diagnostics/`, `exports/`, `updates/`, `browser-engine/`, `browser-profiles/`, `browser-temporary/` | `$HOME/.local/share/kira/` |
| Interface preferences | `$HOME/.config/kira/ui.json` |
| Chat drafts and reusable history | `$HOME/.config/kira/composer.json` |
| Drafts and pending identities of Soul, Research and project tools | `composer.json` in `$HOME/.local/state/kira/souls-ui/`, `research-ui/` and `knowledge-ui/` |
| Service state and logs | `$HOME/.local/state/kira/` |
| Private communication with the service | `$XDG_RUNTIME_DIR/kira/service.sock` (without `XDG_RUNTIME_DIR`: `$HOME/.local/state/kira/runtime/service.sock`) |

Setting `KIRA_HOME` to an absolute path outside the sources, Kira groups
everything in `config/`, `data/`, `state/` and `runtime/` inside that folder;
the value must be the same for interface, service and commands. Uninstalling
the package does not delete this data nor the project folders. References to
saved files may contain absolute paths: if you move folders or change computer,
check that they remain accessible. Profiles and paths are in
[Installation](INSTALLATION.md).

### Database backup

**Settings → Local data → Back up database** (or `kira-desktop rpc
database.backup`) creates a consistent copy of the SQLite database. It does not
include attachments, artifacts, preferences, drafts, browser profiles or the
project folders: to keep everything you also need a copy of the profile's data,
configuration and state folders, with the service stopped. Do not copy the
SQLite file alone while the service is running: confirmed data may still be in
the WAL. Test the restore on a separate copy before replacing the current data.

### Updates at a glance

In **Settings → Local data → Updates**, choose whether to check for releases at
launch and every day. Checks are on by default. With a Windows or Ubuntu
package, you can also turn on **Download updates in the background**. This option is off by default and requires automatic
checks. Kira prepares the latest stable version of your edition directly while
you work.

**Include beta releases** is off by default. The stable channel only offers
new stable releases. The beta channel also includes compatible prereleases
and uses the same signature checks. A beta may contain errors. Choose
**Install beta** to install it. Even if you turned on background downloads
and installation on exit, beta releases require confirmation. Switching back
to stable leaves the installed version in place until a newer stable release
is available. Changing channels does not install anything.

In Terminal use `/update channel` to see your choice, `/update channel beta`
to include prereleases and `/update channel stable` to exclude them. Desktop
and Terminal share the channel in the same profile.

**Keep update history on this computer** is off by default. Turn it on to
record the last 20 installations initiated by Kira in this profile. Open
**Update history** to see versions, dates, package types and sizes. The
difference from the full download compares published file sizes. Actual
traffic also depends on caching and retries. Launch is confirmed only when
the service starts on the expected version. Turning off history stops new
entries and keeps previous records. In Terminal use `/update history on`,
`/update history off` and `/update history` to review the entries.

**Use differential updates to reduce download size** is optional and off by
default for Windows packages. In Kira Terminal use `/update delta on` or
`/update delta off`. This setting applies to the same profile and does not
enable automatic downloads or installation on exit.

When a release offers a smaller compatible `.kdelta` file, Kira reuses parts of
the local installation to rebuild a temporary installer. You can skip
intermediate releases. This saves bandwidth but preparation may need more
time and disk space. For manual downloads from the website always use the
regular `.exe` file.

On Windows you can also turn on **Install on exit when Kira is idle, without
reopening it**. This separate option is off by default. It requires automatic
checks and background downloads. Turning off either also turns off installation
on exit.

When you quit Kira Desktop, Kira only considers a package it has already
downloaded and verified. Hiding the window in the system tray keeps Kira open.
**Later** defers that version until the next launch.

**Update to <version>** shows the release notes. **Later** postpones the
decision. **Skip this version** excludes only that release from automatic
checks. You can still find it through **Help → Check for updates**.

When you choose **Update now**, Kira rechecks the signed checksums online and
verifies the package even if already downloaded. It saves drafts, backs up the
database and asks the service to stop when idle. Ubuntu may require the
administrator password. On Windows the installer shows progress and reopens
Kira. For source checkouts and other methods, see
[Installation → Updating from Kira](INSTALLATION.md#updating-from-kira).

To update by hand: finish the work, pause the queue, close the browser, make the
backup, close the window and run `kira-desktop stop-service` (from source
`uv run kira-desktop stop-service`), which refuses to stop while work is in
progress or a browser is under your control, and says why. After the update
Kira updates the database on its own after a consistent backup; an older
version does not open a newer database, so going back requires the backup made
beforehand. The complete procedure is in [Installation](INSTALLATION.md).

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| **Ctrl+Enter** | Send the message, or send guidance to the active turn |
| **Ctrl+B** | Change the sidebar state (Whole, Icons only, Hidden) |
| **Ctrl+K** | Universal Omnibox: search projects, chats, messages, Souls, Research, Canvas and native actions |
| **Ctrl+N** | New project |
| **Ctrl+L** | Move the cursor to the composer |
| **Ctrl+Shift+N** | New chat in the project |
| **Ctrl+Shift+P** | Quick actions (also `/` at the beginning of the message or after a space) |
| **Ctrl+Shift+R** | Resume work |
| **Ctrl+Shift+Q** | Open the pending questions |
| **Ctrl+Shift+C** | Copy the conversation |
| **Ctrl+Shift+D** | Opens or closes the work panel |
| **Ctrl+W** | Closes the window (Kira stays by the clock when there is a notification area) |
| **Ctrl+Q** | Quit Kira |
| **Ctrl+C** | Copy the selected text (in code blocks without the delimiters) |
| **Ctrl+V** / **Shift+Ins** | Paste text, paths or images from the clipboard |
| **Esc** | Closes the model window, the panel on the right or a box |
| `@` | Search for a project file to insert into the message |

The shortcuts of the folder and file chooser are described in
[The folder and file chooser](#the-folder-and-file-chooser).

## Frequently asked questions and common problems

**I closed the window: does the work continue?**
Yes. The local service continues as long as your user session remains active;
the window is only the view. To interrupt a turn you need **Stop**. Shutting
down WSL or turning off the computer, instead, stops the service too.

**Why does "Completed" not mean the result is right?**
"Completed" confirms that the provider closed the turn. To know what was done
read the tool receipts, the artifacts and the files; if a tool failed, the
activity line says so (**Request finished** with the number of failed
operations).

**The model says it ran a command but I do not see the receipt.** A turn's
receipts sit in its block, above the answer: open it with a click. If it is not
there, it did not run it through Kira: the text is a narrative. Check
**Activity** and the tool rows; if they are missing, explicitly ask for the
operation to be performed or verify it yourself.

**The request failed with HTTP 503 (or another error). Should I resend it?**
The error box shows what the provider reported; Kira resends nothing on its
own. Before retrying, check in **Activity** and in the receipts which actions
had already been performed, so as not to duplicate them.

**The draft is not saved.**
The **Draft not saved** warning indicates that the drafts file has reached a
limit (2 MiB overall, 100 drafts, 262,144 bytes per text) or is not writable.
Copy the text outside Kira before closing, then shorten or delete the other
drafts and remove the images you do not need; clearing the sent message history
does not help, because Kira already discards it on its own to make room.

**The browser asks for consent on every click.**
That is the default behavior. Open **⚙** in the browser and enable **Always
allow the agent's actions in this chat**, or choose **Always allow in this
chat** in the popup. It applies only to that chat; if you change provider or
account or create a branch, Kira asks again for each action.

**Dragging from Windows does not work.**
It depends on WSLg. Copy the files in File Explorer with Ctrl+C and paste them
into Kira with Ctrl+V, or use **Attach** (the C: drive is `/mnt/c`). Wait for
the preview before sending.

**I attached an image but the model does not see it.**
With Ollama images arrive as a textual path. Images as visual content require
Codex, Direct OpenAI, OpenAI API, Google Cloud · Vertex AI, Kira Cloud (models that
accept images), DeepSeek Account (vision models), DeepSeek Web, Claude Code or
OpenRouter with your own key (models that accept images), and a model that supports them: Kira warns if the selected model
does not support images.

**The Send button has become "Send guidance".**
There is an active turn in the chat: the text is added to the work in
progress. For a separate request use **Queue**; to stop the turn use **Stop**.

**The queue does not restart.**
After an error, a cancellation or a service restart the queue stays paused on
purpose. Check the outcome of the last request and press **Resume queue**.

**I can no longer find the beginning of the conversation.**
The view shows the last 60 runs and 600 rows. Nothing has been deleted:
**Export chat as Markdown** saves the whole conversation, and the model can
re-read the earlier passages through **Read source** and the search in the
chat history.

**The model is not in the list, or it is but the request fails.**
Press **Refresh** in **Models** and check the provider status (amber or red
dot). A model in the catalog does not prove that your account can use it: only
a successful response confirms that. For Codex also check **Codex executable**
in **Settings → Connections**.

**Ollama is extremely slow or does not respond.**
With internal reasoning on and a long history it can take minutes before
sending data; Kira waits up to ten minutes between one update and the next.
Reduce **Requested context** in the work panel (**Session** tab) or turn
internal reasoning off;
check in Ollama that the chosen model and context fit in memory.

**I want to change the project permissions but the field is locked.**
Permissions are changed in **Actions → Project permissions** only when there is
no active work in the project: wait for the end of the turn or use **Stop**,
then **Save**.

**Where do screenshots and attachments end up? Does the backup include them?**
In `$HOME/.local/share/kira/` (`captures/`, `attachments/`,
`image-attachments/`, `artifacts/`). **Back up database** copies only the
database: for a complete backup also copy that folder and the configuration
and state folders, with the service stopped.

**Kira restarted and a Team or a goal is stopped.**
That is intentional: after an interruption Kira does not repeat operations
with an uncertain outcome. Check the preserved state and resume explicitly
with **Resume team**, **Continue team** or `/obiettivo riprendi`.

**Can I use Kira in English?**
Yes: **Settings → Appearance → Interface language → English**. It changes only
the interface, not the language the model answers in.
