# Providers and models

*[Leggi in italiano](../it/PROVIDER.md)*

Kira is not a model: it is the application that talks to the model you choose.
This guide explains how to connect each supported provider, who executes the
tools in each case, how context is handled, which limits exist and how to read
**Usage and resources**. It is written for people who want to use Kira with
their own account or with a local server and understand what really happens
behind every answer.

## Overview

| Provider | How it connects | Who executes the tools | Isolated browser and Kira's Computer | Attached images | Team | Autonomous goals | Research (proposals from the model) | Reasoning summary |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Ollama** | An Ollama server already installed; endpoint in **Settings → Connections → Ollama endpoint** | Kira | Yes (tools verified on first use; screenshots only with a model that accepts images); no Computer without vision | No (paths as text only) | Yes | Yes | Yes | No |
| **Codex** | Codex installed separately; **Models → Codex → Sign in with Codex** | The provider (Codex native tools, observed by Kira) plus the Kira tools via MCP | Yes | Yes (up to 4 PNG) | Yes | Yes | Yes | Yes |
| **Direct OpenAI · ChatGPT** | **Continue with ChatGPT** in **Models → OpenAI · ChatGPT** | Kira | Yes | Yes (up to 4 PNG/JPEG/WebP/static GIF) | Yes | Yes | Yes | Yes |
| **OpenAI API** | **Models → OpenAI API** with the project key or `OPENAI_API_KEY` | Kira | Yes, Computer with vision | Up to 4 with compatible models | Yes | Yes | Yes | If the model provides it |
| **Google Cloud · Vertex AI** | **Models → Google Cloud → Add / Switch Google account** (isolated OAuth2 PKCE), read-only system `gcloud` ADC, or API Key | Kira | Yes | Yes (PNG/JPEG/WebP/GIF) | Yes | Yes | Yes | Yes |
| **Kira Cloud** | **Models → Kira Cloud → Sign in or sign up in the browser**: sign-in is confirmed in the browser, with no API keys | Kira | Yes (Computer with vision for models that accept images) | Yes, with models that accept images | Yes | Yes | Yes | Yes (for reasoning models) |
| **OpenAI-compatible endpoint** | A local server already running (llama-server, LM Studio, Jan, vLLM); address and optional key in **Settings → Connections → OpenAI-compatible endpoint** | Kira | Yes (tools verified on first use; Computer only when the server declares vision) | No | No | Yes | Yes | Yes (when the server sends `reasoning_content`) |
| **Claude API** | Off by default: **Settings → Connections → Claude API**. API key saved in Kira (`0600`), or `ANTHROPIC_API_KEY` or `ant auth login` | Kira | Yes (Computer with vision) | Yes, with models that accept images | No | Yes | Yes | Yes |
| **Kira Local** (preview) | Off by default: **Settings → Connections → Kira Local (preview)**. Uses the models already downloaded with Ollama; Kira downloads the llama.cpp engine on the first message | Kira | Yes (tools verified on first use) | Only if the model has an image projector | No | Yes | Yes | Yes (if the model sends `reasoning_content`) |
| **DeepSeek Account** (experimental) | **Models → DeepSeek API → Sign in with DeepSeek**, or **Use DeeperSeeker** | Kira | Yes | Yes, vision models only | Yes | Yes | Yes | No |
| **DeepSeek Web** (experimental) | The web session's `userToken` pasted into the **DeepSeek Web · direct access** panel | Kira (text protocol) | Browser yes, Computer no | Yes (DeepSeek V4 Flash web, DeepSeek Reasoner web) | No | No | Yes | Yes, with DeepSeek Reasoner (web) |
| **Claude Code · personal use** (experimental) | `claude-code` extra from source; sign-in already done in Claude Code | The provider (Claude Code built-in tools) plus the Kira tools via MCP | Yes | Yes (up to 4 PNG) | No | Yes | Yes | No |
| **OpenRouter with your own key** | **Models → OpenRouter with your own key → OpenRouter API key** (`sk-or-v1-...` stored in your local `0600` profile) or `OPENROUTER_API_KEY` env var | Kira | Yes (Computer with vision for multimodal models) | Yes, with models declaring `image` input in `/api/v1/models` | Yes | Yes | Yes | Yes (for models with `reasoning` / `thinking`) |

The "Who executes the tools" column is the most important difference between
providers. With Ollama, the OpenAI-compatible endpoint, Kira Local, Direct OpenAI, OpenAI API, Google
Cloud · Vertex AI, Kira Cloud, Claude API, DeepSeek and OpenRouter with your own key the model *asks* Kira to
read a file, run a command or open a page, and Kira performs the operation
applying the project's permissions, modes and approvals. With Codex and Claude
Code, file operations and commands are executed by the provider's runtime; Kira
observes them, records them as receipts in the chat and binds them to the
project permissions through the provider's sandbox or filters. With **Trusted
host** and **Full access** the commands of these two providers have no sandbox
at all: what is restricted, and what is not, is described in
[Permissions and security](PERMISSIONS_AND_SECURITY.md#what-trusted-host-really-restricts).

## Principles shared by all providers

**You choose the model, for every chat.** Open **Models** (*Provider and Model
Hub*, also reachable from the model chip below the composer, which opens
**Provider, model and reasoning**). Providers are a row of buttons; each model is
a card with its identifier, declared tools, size or context window when known
and available reasoning levels. **Use model** selects it for the current chat.

**In new installations every provider starts off.** At the first start Kira
opens **Welcome to Kira**: a local-only check of the computer (graphics card,
memory, Ollama models on disk), three recommended providers to turn on with one
click and every other provider with a switch (see the [User
guide](USER_GUIDE.md#choosing-providers-at-the-first-start)). Until you turn one
on, Kira contacts no provider. Upgrading from an earlier version shows no such
window and keeps the same providers on as before. The window opens again at any
time from **Help → Choose providers…**.

**Turning individual providers on or off.** Each provider's status card in
**Models** includes the **Disable provider** / **Enable provider** button: that
is where any provider is turned on or off, also after the first start. For the
OpenAI-compatible endpoint, Claude API and Kira Local the same switch is also in
**Settings → Connections**. When you turn a provider off:
- Kira no longer contacts it: no catalog, status, account, balance, local
  servers or programs (Codex, Claude Code, llama-server), neither at startup nor
  in the background;
- the service refuses to use it (`PROVIDER_DISABLED`) from chats, Teams,
  Activities, schedules, a provider switch in a chat, MCP and the command line;
- its pill in **Models** displays `· Off` at reduced opacity and hides the
  configuration panel and model cards;
- it leaves the selectors of the composer and of the Team editor;
- saved sign-ins and keys stay where they are: turn it back on and everything
  is still there.

You can also turn off the last provider that is on: the composer then does not
send and shows **Choose providers**. A provider with work in progress turns off
once that work ends. The choice is a service setting (`<provider>_enabled`),
not an interface preference.

**The provider status is a colored dot** below the row of buttons:

| Color | Meaning |
| --- | --- |
| Green | Connected, catalog available |
| Amber | To be connected, or connected but without models |
| Red | Unavailable (server unreachable, executable missing, sign-in expired) |
| Gray | Provider disabled by the user or initial check in progress |

**A listed model is not a right to use it.** The catalog says what the provider
exposes to your account or your server; only a completed response confirms that
the model is really usable with your permissions and your plan. This applies to
special access programs, vision models and reasoning levels.

**Kira does not change model, account or provider on its own, with two
declared exceptions.** If a request is rejected because of authentication,
quota, account policy or an unavailable model, the error stays visible and the
chat keeps the configuration you chose: no alternative model is selected, no
paid API key is used, no billing tier is changed. The two exceptions apply to
the single request, are reported by a **NOTICE** in the chat and do not alter
the model selected for the chat:

- **OpenRouter, free models** (`:free` and `openrouter/free`): when the chosen
  free model is saturated or does not answer, Kira completes the request with
  another free model (see
  [Anti-stall protection and automatic fallback](#anti-stall-protection-and-automatic-fallback-for-free-models)).
- **Google Cloud · Vertex AI**: Kira alternates the connected Google accounts
  you have not excluded and, with the default setting, when the quota is
  exhausted or the model does not answer it may complete the request with a
  lower Gemini model, which Google bills at its own rates. The model change is
  turned off from the provider's panel (see
  [Account pool and model continuity](#account-pool-and-model-continuity)).

**Credentials stay within the provider's official flow.** Kira does not read
browser cookies, does not import authentication files from other applications
and does not copy tokens into the database, the events, the exports or the
diagnostics. When Kira manages a sign-in (ChatGPT, OpenAI API, Google Cloud, Kira Cloud,
DeepSeek Account, DeepSeek Web, the optional key of the OpenAI-compatible
endpoint, OpenRouter with your own key), the credentials live in private files of the Kira
profile (`0600`), separate from the conversation data.


**Provider data** shows the raw JSON returned by the catalog, collapsed until
you open it. No value is invented: what the provider does not declare (size,
context window, image support) remains unknown in the model card too.

**Shared settings** are in **Settings → Connections**: **Tool timeout
(seconds)**, **Tool round limit (0 = unlimited)** and **Maximum output per
run** apply to all providers and take effect with **Save settings**. While work
is running, connections and limits cannot be edited; interface preferences can.

## Ollama

Ollama is the provider for local models (or models on a server of your own).
Kira connects to Ollama's native API and manages the whole tool loop itself.

### Connecting

You need an Ollama server already running with at least one model installed.
Kira does not install Ollama, does not download models and does not download
weights: if the catalog is empty, the dot stays amber until you install a model
with Ollama's tools.

The default endpoint is `http://127.0.0.1:11434` and refers to the system where
the Kira service runs. To use a server on another machine, enter the full
address (HTTP or HTTPS) in **Settings → Connections → Ollama endpoint** and
press **Save settings**. Keep in mind that a remote endpoint receives the whole
chat context (files read, project memory, screenshots). An address with embedded
credentials (`http://user:password@…`) is rejected. Kira never changes the
endpoint on its own.

After every request Kira asks Ollama to keep the model loaded for 10 minutes, so
a pause between messages does not force a reload. For that whole time the model
uses RAM and graphics memory: on a computer with little memory a lower value is
better. Change the value in
**Settings → Connections → Keep the Ollama model loaded after use**; with 0 Kira
does not send it and the Ollama server setting (`OLLAMA_KEEP_ALIVE`) applies.

If the Ollama server does not recognise a model's format (unknown tokenizer or
architecture), the chat error names the installed Ollama version and asks you to
update it: recent models often need an equally recent Ollama.

To use Kira's isolated browser with Ollama too, install the engine once with:

```sh
kira-desktop browser-install
```

### Tools: verification on first use

Ollama's catalog declares whether a model "supports tools", but the declaration
is not enough. The first time a chat asks a model for tools, Kira runs a short
check with no side effects: it asks the model to return a random value through
a function call and checks that the response is a valid call with that exact
value. The outcome applies to that model on that endpoint for as long as the
service keeps running; the check is repeated if the model is updated or the
chat's reasoning setting changes. If it succeeds, tools are enabled; if the
model answers without the expected call, it remains available for conversation
only and the chat flags it with the notice
`Chat-only mode: tool capability was not verified`. A connection error during
the check stops the turn with its message, and the check runs again on the next
turn. The outcome stays among the run's recorded events.

On the **Models** page the model card shows **Verified tools** once the check
has passed for that model on that endpoint since the service started; an
updated model returns to **Tool support advertised · checked on first use**
until it is checked again. The page only reads recorded outcomes and never runs
a check. The check and the card work the same way with DeepSeek Account, which
uses this tool loop.

In a new chat **Tools** is on when the model declares tool support; you can turn
it off before sending the first message.

With tools verified and **Tools** enabled in the chat, the model receives the
Kira tools allowed by the context: files and commands according to the project
permissions, history and persistent questions, assistant and Team operations,
Research, Knowledge, project tools, goals, browser and Computer. Every call
still goes through the Kira service's permission, mode and approval checks; a
write requires the expected file hash and commands use explicit arguments, with
no shell interpretation.

With **Tools** disabled, Ollama receives only the browser and Computer tools, if
they are enabled for the chat. The browser's text tools require the check
described above; screenshots, **Kira's Computer** and visual control also
require the model to declare image support. Screenshots are sent in the message
to the model and are not saved in the chat events. A model without vision has
no access to Kira's Computer.

Images attached by the user are not sent to Ollama: the model receives only the
path as text.

### How Kira instructs the model

When tools are available, Kira adds Ollama-specific instructions: perform the
next step with a tool instead of merely announcing it, and keep going after the
results until completion or a concrete blocker. This improves the behavior of
local models but cannot force them: the call remains the model's decision. A
text that says "I ran the command" without a matching receipt is not an
execution.

When the model can write files, Kira also asks it to write long content **in
parts**: `write_file` replaces a whole file, so each call should stay short
(about 300 lines at most) and a large program should be split into several
files, first a skeleton (for example `index.html` loading `style.css` and
`game.js`) and then each part with its own call. This also applies to Kira
Local and the OpenAI-compatible endpoint. If a model still writes a huge file in
one call, ask for it explicitly: "write the game in several files, one at a
time".

### Context, window and internal reasoning

An Ollama chat has a context managed by Kira, as DeepSeek Account does. Without
it Ollama would receive the whole history and, past the model's window, drop
the beginning of the request without saying so. Kira instead plans every
request below a threshold of the effective window and, when the next request
would pass it, compacts **before** sending it, never during an answer. The
threshold is set in **Settings → Connections → Local model compaction
threshold**: by default it is **75%** of the window (50% to 95% can be chosen);
the rest leaves room for the answer and one tool result, and covers the
estimate's error before the first measurement. The same threshold applies to
the [OpenAI-compatible endpoint](#openai-compatible-endpoint). The **Compact
local model chats before the context fills up** switch turns compaction off: an
Ollama chat then receives a recent, limited window of the history.

The effective window is, in this order:

1. the chat's **Requested context** (`num_ctx`), capped at the length the model
   was trained for;
2. with the default value, the context Ollama loaded the model with
   (`/api/ps`);
3. the model's own `num_ctx` parameter (Modelfile);
4. when the model is not loaded, Kira asks Ollama to load it (the request would
   load it anyway) and reads the loaded context again;
5. when none of these answers, **4,096 tokens**, Ollama's default on GPUs under
   24 GiB, shown as "assumed" in the **Context and memory** panel.

Compaction works in tiers, cheapest first:

1. older tool results are shortened (their beginning and end stay), both in
   earlier turns and in the tool rounds of the current request, except the most
   recent ones;
2. the oldest turns are replaced by a structured summary written by the local
   model, with checked memory and sources (`h:…`); when a small model does not
   return valid JSON, Kira falls back to a summary without the model that keeps
   the user's requests and corrections, and says so in the chat;
3. if that is still not enough, the older tool rounds of the current request
   become one line each, and at last only the newest result stays whole.

Instructions, project context, **Important chat notes**, the goal and the last
complete turn are never compacted. The original history always stays in the
chat archive: a model with verified tools retrieves it through the history and
Knowledge tools. When a request does not fit the threshold even after
compaction, or Ollama counts a prompt at the edge of the window, the chat says
so instead of letting Ollama cut it silently. To calibrate its estimate Kira
uses the token count Ollama returns (`prompt_eval_count`), ignoring counts that
Ollama's cache made smaller. The **Context and memory** panel shows the window,
threshold, window source, number and method of compactions, and offers
**Compact now**. When a long chat moves to the context managed by Kira (for
example when compaction is turned back on), its older turns are shortened
without calling the model, so that starting is not slowed down.

In the work panel, **Session** tab, you find two options that are saved with
the chat:

- **Requested context**: the model's default value or **32K**, **128K** and
  **256K**. It is a request, not a guarantee: larger windows use more memory
  and can slow down or prevent the model from loading. After changing it, check
  in **Usage and resources** the context actually loaded and the memory used by
  Ollama.
- **Model internal reasoning**: default, disabled or enabled. With Ollama 0.34.3
  or later, when the model lists its own controls in `/api/show` (for example
  `low`, `high`, `max`), the menu offers exactly those. Kira neither
  shows nor saves the internal reasoning text; it stays in the in-memory
  exchange of the turn and is removed from the stored messages.

### Long answers: wait, progress and cap

A local model can work on one answer for a long time: read a long history,
reason for thousands of tokens, then write a tool call as long as a whole file.
Ollama streams the reasoning while the model writes it, but a tool call **only
when it is complete**: meanwhile the connection stays silent, even for many
minutes, with the model at work. For Ollama, Kira Local and the
OpenAI-compatible endpoint on this computer or a private network:

- **Longest wait without data**: in **Settings → Connections and tool limits →
  Longest wait without data from a local model** (**30 minutes** by default,
  from 0 to 1440; **0 = no limit**). It counts the time between one piece of
  data and the next, not the length of the turn, and includes reading the
  prompt before the first token. **Stop** is always available.
- **Progress on the status line** of the chat, above the composer: "The model is
  reading the request · 2 min" before the first token; "The model is reasoning ·
  12,034 tokens · 11 min" while it reasons (the reasoning text stays hidden,
  only the pieces that arrive are counted); with llama-server, which streams tool
  calls while they are written, "The model is writing with write_file
  (index.html) · 12,345 characters"; after a minute without data, "The model is
  writing without sending text · 3 min (with Ollama this happens while it
  prepares a tool call)". Progress adds no rows to the conversation.
- **Maximum length of an answer**: in **Settings → Connections and tool limits**
  (**32,768 tokens** by default, reasoning included, from 1,024 to 1,048,576).
  Kira sends it as `num_predict` to Ollama and as `max_tokens` to llama-server.
  With the OpenAI-compatible endpoint the smaller of the cap and a quarter of the
  window reported by the server applies, because some servers refuse requests
  that would not fit; Kira Local's llama-server gets the whole cap and stops by
  itself if the context fills up first. It does not reload the model and leaves
  the prompt cache and compaction alone.

If the wait exceeds the limit, the turn is interrupted with `LOCAL_MODEL_SILENT`
and the error card explains the likely case: when no token had arrived yet, a
prompt that took too long to read (raise the limit, choose a smaller context or
start a new chat); when the model had already started answering through
Ollama, a very long tool call, which Ollama sends only at the end (ask for large
files in parts, use [Kira Local](#kira-local-preview) or raise the limit). If the
answer reaches the cap, the turn is interrupted with `LOCAL_OUTPUT_CAP` instead
of being cut silently: the chat says so, and a tool call left half-written is
not executed. Ask for the work in smaller steps or raise the cap.

### Recovery from the "No user query found in messages" error

Some local model templates reject a request whose last message is a tool
result, answering with the error `No user query found in messages`. When Kira
recognizes exactly this error after a tool result, it repeats the request once
as an explicit continuation, keeping the results already obtained in the
context without re-running anything. The recovery is limited to a single
attempt per run and does not apply to other server errors.

### Limits and safeguards

- Three identical consecutive tool requests, with the same result, stop the
  turn with an explicit no-progress reason. The comparison ignores the
  identifiers Ollama assigns to each call.
- **Tool round limit** in **Settings → Connections** (`max_tool_rounds`) sets
  the maximum number of tool rounds per request; 0 means unlimited.
- The output sizes of commands and files follow **Maximum output per run**;
  commands follow **Tool timeout**.
- If an interrupted history contains a tool request with no recorded result,
  the next turn receives an `UNKNOWN_OUTCOME` outcome and the instruction to
  inspect the current state: Kira never repeats an uncertain effect.
- Very large catalogs or proxies that compress responses may be rejected (Kira
  requests uncompressed responses and limits the size of the metadata); the
  error is visible and no endpoint is changed.
- An error returned by Ollama reports the server's text together with the HTTP
  code, for example when the model requires more system memory than is
  available.

**Stop** closes the stream to Ollama and cancels the local work started by Kira;
it does not guarantee that the server stops generating immediately.

### Branching, queue and modes

Ollama uses the same queue, the same archive and the same chat goals as the
other providers. **Plan**, **Review** and **Recap** reduce the local
permissions to read only for that request; there is no provider-native mode.
**Continue from here** creates a new branch by copying the readable text
context within declared limits; it does not clone an Ollama process and does
not undo changes already made to files. Guidance sent while work is running is
added to the next request to the model, after the response or tool already in
progress.

Ollama does not provide a public reasoning summary: the **Reasoning summary**
panel says so and does not show the raw internal reasoning.

## Codex

Codex is OpenAI's agent, which runs as a runtime on your computer. With this
provider Kira does not execute the tools: it starts the Codex app server,
passes it the request and the project context, and observes what Codex does.

### Installation and sign-in

Codex must be installed separately: the Kira package includes neither the
runtime nor an account. By default Kira looks for the `codex` command in the
`PATH`. If it is not found (typical when Codex is installed with npm or nvm and
the app is started from the menu or from systemd), enter the absolute path of
the executable in **Settings → Connections → Codex executable**. For an absolute
path, Kira adds its folder to the child process's `PATH`, so that npm wrappers
find their own Node interpreter. Kira does not update or replace the Codex
installation and does not modify its global configuration.

In **Models → Codex** press **Sign in with Codex**: Kira asks Codex to start the
official login with the ChatGPT account and opens the browser. The Codex service
process stays alive until the browser completes the sign-in; Kira receives only
the outcome (succeeded or failed) and neither reads nor stores the tokens. After
signing in, press **Refresh** to load the catalog. The status line shows the
account type, plan and, when reported, workspace name without the e-mail
address.

### Native tools, attached images and receipts

Codex uses its own tools to read and write files and run commands. Kira
receives the start and completion events of every operation and shows them as
receipts in the chat; it does not execute them a second time. A file written by
Codex becomes an artifact only if Kira can resolve it inside the project and
compute its hash; a file produced by a native command may not appear among the
artifacts and must be inspected with **Open folder**. When Codex generates an
image with its native tool (`imageGeneration`) and the project allows writes,
Kira copies the generated image into `generated_images/` inside the project root
and records it among the artifacts. Images attached to the message (up to four
images per request, normalized by Kira into private PNGs) are sent directly with
the current turn to Codex; earlier turns remain managed in the provider's native
thread. Codex's private reasoning does not enter the conversation.

### Permissions: from Kira to the Codex sandbox

The project permission chosen in Kira is translated into the Codex sandbox on
every request:

| Kira permission | Codex sandbox | Effect |
| --- | --- | --- |
| **Read only** | Read-only permission profile (on Windows and with Codex before 0.162.1: `read-only`) | No writes, network disabled; on Linux with Codex 0.162.1 or later commands read only the project |
| **Project write** | Project-write permission profile (on Windows and with Codex before 0.162.1: `workspace-write`) | Writes only inside the project root, never in `.git` or `.codex`, network disabled, temporary folders excluded; on Linux with Codex 0.162.1 or later commands read only the project |
| **Trusted host** / **Full access** | `danger-full-access` | Commands run as your user, with no file system containment |

Codex runs commands even with the lowest permissions: on Windows, and with Codex
versions before 0.162.1, those commands can read every file of your user. Kira
recalls this below the chat; the details are in
[Permissions and security](PERMISSIONS_AND_SECURITY.md#codex-with-the-lowest-permissions).
With trusted host there is no containment at all.

Model, reasoning level, folder, sandbox and permission profile are checked before every turn; there
is no fallback model and no service tier chosen by Kira. The child process
environment is limited to the base set expected by Codex.

### Approvals

Ordinary operations authorized by the project permission proceed without
repeated confirmations. An unexpected approval request cannot widen a read-only
or project-write permission. With trusted host, Kira can show you Codex's
requests and accepts only decisions on a single operation (accept, reject,
cancel): it never installs permanent changes to the command or network policy,
and it rejects requests for additional permissions. Codex's structured questions
arrive as persistent Kira **Questions** and never become an approval or an
implicit consent.

### Native planning, guidance and branching

- **Plan** uses Codex's native collaboration mode, when the runtime exposes it;
  ordinary requests explicitly select the default mode, so a previous plan does
  not stay "stuck". The final plan appears in the chat as a formatted response.
  Applying it requires a new request in **Execute**.
- **Send guidance** during a turn uses the native delivery to the active turn.
  Kira records the guidance as a message only after Codex confirms it; the
  confirmation means that the text was delivered, not that the model has
  already applied it. A delivery with an uncertain outcome is not repeated and
  is never redirected to a different turn.
- **Continue from here** creates a native branch of the Codex thread: the new
  branch inherits the provider's internal context, while Kira's local history
  starts over from the new requests (**Open original chat** in the banner shows
  the previous messages). Intermediate points require a turn boundary recorded
  by the provider; for older chats only the end may be available. A native goal
  copied into the branch does not restart on its own.

### Compact context

**Manage chat → Compact context** asks Codex to compact its own thread. It
requires an idle chat and a confirmation; Kira waits for the provider's actual
confirmation (it is not enough for the request to be accepted) and keeps its
own local history intact. No amount of saved tokens is promised. At the end,
the app server used for the operation is shut down; Codex's configuration and
credentials do not change.

### Native Codex goals

Codex can have its own internal goals, distinct from Kira's chat goals and
autonomous goals. If a native goal is still open, Kira may refuse to resume the
thread or to run **Compact context**, to prevent Codex from continuing unmanaged
work on its own. Kira does not pause, complete or rewrite that goal: it must be
resolved in Codex.

### Teams and questions

Team members use independent Codex threads with the same model, reasoning and
project permission; Codex's internal delegation to sub-agents is disabled, so
the list of members you see in Kira is the real one. Structured questions (at
most three per request, six options each) are persistent Kira **Questions**: no
timeout supplies a default answer and an answer sent late does not start a new
turn.

### Interruption

**Stop** asks Codex to interrupt the turn. If the confirmation does not arrive
within 15 seconds, the turn stays recorded as interrupted with an unknown
outcome. Resuming means sending a new explicit turn on the saved thread, not
repeating the interrupted work.

### Account usage

In **Usage** or **Manage usage**, the **Account usage** panel reads the limits
of the account signed in to Codex: for each quota group, the reported windows
(their duration determines the name), the percentage used and remaining, the
reset date and, when present, the credit balance as a provider string, with no
inferred currency. **Refresh** performs a new read; it does not create turns,
does not redeem resets and does not buy credits. A missing value stays **Not
available**: it means neither zero nor unlimited. The Codex account may differ
from the one connected to Direct OpenAI, and Kira does not treat them as the
same account based on e-mail or plan.

### Reasoning summary

Codex provides the public reasoning summary; see the final section.

## Direct OpenAI · ChatGPT

This provider talks directly to the OpenAI API using your ChatGPT plan, through
the official **Sign in with ChatGPT** flow. It does not involve Codex: the tool
loop, permissions, questions and Team are managed by Kira.

### Connecting

In **Models → OpenAI · ChatGPT** press
**Continue with ChatGPT**. The browser opens with the official sign-in:
authorize Kira and enable the use of your ChatGPT plan. A valid identity without
that permission cannot run inference. Return to Kira, press **Refresh status**
and choose a model from your account's catalog.

The flow uses a public client with PKCE, a temporary listener on `127.0.0.1`
and verification of the identity token; only the sign-in button opens the
browser. If you abort the sign-in in the browser, press **Cancel sign-in** in
the panel. Tokens are renewed and replaced together; they stay in a private
folder of the Kira profile and are excluded from the database, events, project
context, exports and diagnostics. Kira also registers the current and previous
values with its own redaction filter, so that an accidental echo in a tool
output does not show them in clear text.

### Shared plan and app limits

Usage shares your plan's availability and the specific limits assigned to the
Kira app. They are managed at
[ChatGPT → Settings → Usage](https://chatgpt.com/settings/usage); in Kira,
**Plan usage ↗** and **Copy link** lead to the same page. The integration does
not expose weekly quotas or credits: Kira does not infer them from the response
tokens and does not replace them with the Codex account data.
An app limit error (`subscription_sharing_usage_limit_exceeded`) is shown
prominently and does not mean that the whole plan is exhausted, nor does it
indicate a reset time. Kira never switches to a paid API key.

On first use a notice appears that you can dismiss; the choice is remembered in
the private interface preferences.

### Multiple accounts and the account bound to the chat

You can connect several accounts with **Add account**, choose the **Account for
new chats** in the panel menu and disconnect one with **Disconnect account**.
Every direct chat stays bound to the account it started with, even if you later
choose another account for new chats; model changes and Team continuations keep
the binding. To change the account of an existing conversation, use the
provider selection in the chat (see below).

Changing the active account is blocked while there is direct work, queues or
pending reservations; a sign-in in progress blocks new direct requests. Logging
out attempts remote revocation and deletes the local tokens: if the remote
revocation is not confirmed, Kira reports it and you can always disconnect Kira
from the ChatGPT settings.

### Tools and images

The model calls named functions and Kira executes them: file reading and
writing (with a control hash), commands with trusted host, structured
questions, Kira and Team operations, Research, browser and Computer. Only a
successfully completed response authorizes the execution of the calls it
contains; an incomplete, failed or interrupted response executes nothing. The
results go back to the model with the call identity, and an effect already
completed is never repeated.

Images added with **Attach** or pasted (up to four per request, PNG, JPEG, WebP
or static GIF) are sent as visual content, with a preview before sending; a
plain pasted path stays text. Actual support depends on the model and the
account. The originals stay separate from the active context: attachment limits
may prevent older images from being resent, and Kira reports it.

### Hosted web search and browser

In the chat's web settings (**⚙** icon in the browser bar) choose the **Web
search mode** (**Live access**, **Indexed content** or **Search disabled**) and
enable the browser. The web search hosted by OpenAI depends on the model and
the account's authorizations; a refusal is shown without changing model or
billing. Sources appear as links in the responses and are not invented.

Kira's isolated browser and **Kira's Computer** work with this provider: pages
open in the **Browser** panel next to the chat, Kira runs the browser tools
locally and passes the screenshots to the model as images. Visual control uses
Kira's custom tools, not OpenAI's native "computer" tool, which is not available
on this path and which Kira does not request. Details and consents in
[Browser and Computer](BROWSER_AND_COMPUTER.md).

### Persistent context and compaction

Direct OpenAI has no thread saved on the server: Kira sends the history with
every request and keeps a typed state across turns and restarts, bound to
chat, account and model. It reads the whole original history in order and
compacts it automatically near the working limit of the selected model, with no
fixed cut-off of requests. You can force a compaction with **Compact now** in
**Context and memory**. The catalog's default and maximum capacity remain
distinct and estimates are reported separately from the provider's measures.
How it works in detail: [Context and memory](CONTEXT_AND_MEMORY.md).

### Reasoning summary

Ordinary requests ask OpenAI for the public reasoning summary, without changing
model, level or account. If a model explicitly rejects the option, Kira repeats
the request once without it; a missing summary does not interrupt the work.
Auxiliary compaction requests do not ask for summaries.

### What is not included

Connectors, image, audio and video generation, file uploads to the API, native
turn guidance and native branching are not part of this provider. Portable
branches (**Continue from here**) work.

### Disconnecting

**Disconnect account** in the panel removes the local tokens and requests
remote revocation. Alternatively, revoke the authorization from the ChatGPT
settings. Finish the direct work first and empty or complete the queue.

## OpenAI API

Choose **OpenAI API** to use your OpenAI project's key. Text chats use the
Responses API. [OpenAI bills API usage separately from your ChatGPT
plan](https://help.openai.com/en/articles/9039756). Kira Cloud credit is
separate. To use your ChatGPT plan, choose
[Direct OpenAI · ChatGPT](#direct-openai--chatgpt).

### Connecting your key in Kira Desktop

1. Open **Models → OpenAI API** and click **Enable provider** if it is off.
2. Use **Manage keys** to open the [OpenAI API keys
   dashboard](https://platform.openai.com/api-keys). Paste the key only in
   the **OpenAI API key** field and click **Save key**.
3. Click **Check connection**. Kira reads the [project
   catalog](https://developers.openai.com/api/reference/resources/models/methods/list)
   without sending a message. This check does not verify credit, limits or
   access to every model feature.
4. Click **Refresh** if needed. Choose a model with **Use model**, then
   a reasoning level if available. To try it out, open a read-only chat
   and send a short question. This request uses your API project.

A saved key takes precedence over `OPENAI_API_KEY`. Kira keeps it in the
private `openai-api/account.json` file in the profile's configuration
directory. **Remove saved key** deletes the local copy. If the service can
see the environment variable, it will use it from then on. After changing
the variable, quit Kira and restart the service with the new environment.
To revoke a key, use the OpenAI API keys dashboard.

### Choosing a model and tracking usage

The picker filters the catalog to chat, image and speech model families
Kira recognizes. Transcription, embeddings and Realtime models are excluded. If a model is missing, check the project associated with
the key and its permissions. A catalog entry does not guarantee every
feature works. Image input, tools, reasoning summaries and web search also
depend on the model and account.

If available, [GPT-6.3 Astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra)
has ID `gpt-6.3-astra`. Kira offers `low`, `medium`, `high`, `xhigh` and
`max` reasoning levels. With tools enabled, project permissions apply.
Kira manages context, compaction and guidance during work. Desktop also
supports Teams, goals and Research. OpenAI-hosted web search is off by
default and may incur extra charges. Choose a mode in the chat's web options.

Token estimates depend on reported usage and available prices for the
model. For an estimate in euros, enter **Euros per 1 USD**. The exchange
rate is manual and budgets remain in USD. Estimates may exclude hosted tool
fees or special project terms. Open **OpenAI usage** to see amounts recorded
by OpenAI. If you have set a USD budget and the model price is unknown,
Kira pauses automatic goals, schedules and Teams subject to that budget.
You can still send manual requests, which OpenAI may bill even when no
estimate is available.

### Images and speech with OpenAI API

Choose a dedicated model in **Models → OpenAI API** or use `/model` in
the terminal. Send manual requests one at a time. Chat features in the
table such as Teams, goals, queues, web search and agent tools require
a text model. Kira keeps the conversation transcript out of media requests.
OpenAI can charge for each submission, including retries. Check **OpenAI
usage** to review charges.

- **Images.** With a compatible `gpt-image-*` model, describe an image
  to generate or attach up to four images and describe the edit.
  The result is a PNG. In the terminal, use `/attach path` for each
  reference and `/attach --clear` to remove pending attachments.
  **If you attach no images**, Kira may resend the last image generated by
  the same model in the same chat to OpenAI as an editing reference.
  To start without references, open a new chat and check for attachments.
- **Speech.** With `gpt-4o-mini-tts`, `tts-1` or `tts-1-hd`, send up to
  4,096 characters of text to read, without attachments. Kira generates a
  WAV file. In Desktop use the **Voice** bar. In Terminal open `/providers`,
  highlight **OpenAI API**, press **Ctrl+A** and select **Voice**.
  You can adjust the speed and, with `gpt-4o-mini-tts`, the style.
  Tell listeners that the voice is AI-generated. [OpenAI has announced that
  these three models will shut down on January 6, 2027](https://developers.openai.com/api/docs/guides/text-to-speech).
  Availability depends on the service and your API project.

In **Execute** mode, if the project allows writes, Kira saves files in
`generated_images/` or `generated_audio/`. If it cannot write to the project,
Kira keeps them in the private profile. Kira Terminal shows how to open the
saved file. With `--json`, the tool target includes the project path and
internal profile paths remain hidden.

### Connecting your key in Kira Terminal

Open `/providers`, select **OpenAI API** and press **Enter** to enable it
if needed. Press **Ctrl+A** to open the account. Choose **Enter OpenAI API
key** and paste the key in the masked field. To check it, reopen the account
and choose **Check connection**. Select the model and reasoning level with
`/model`. For an OpenAI API chat, use **Web search for this chat** in the
account panel. The setting applies to that chat alone.

With the key already configured you can send a request from a Kira
project folder. Pass only the model identifier on the command line.

```sh
kira -p "Reply only with OK" --model openai_api:gpt-6.3-astra
```

## DeepSeek Account (experimental)

DeepSeek Account uses the sign-in with your DeepSeek account, with the DeepSeek
Harness flow as the protocol reference: you do not enter an API key, except in
DeeperSeeker mode (see below). Inference happens on `api.deepseek.com`; the
tools are Kira's. It is an experimental integration that follows a rapidly
evolving project.

### Sign-in

In **Models → DeepSeek Account** press **Sign in with DeepSeek**. Kira opens the
system browser with a PKCE flow, a callback on an exact local address and state
checking; the grant is saved privately in the selected Kira profile. Kira does
not read cookies and does not import Harness code. After signing in, press
**Refresh status**, refresh the catalog (which comes from the account's model
list) and choose the model. **Cancel sign-in** aborts a sign-in in progress.

Read the notice in the panel before signing in: the account exchange may create
a managed key on the DeepSeek platform that the local logout might not revoke.
**Disconnect from Kira** deletes the local grant and asks DeepSeek to end the
account session without checking the outcome; it does not open the site's
logout and cannot guarantee the revocation of that key: check it in your
DeepSeek account.

### Tools, images and context

The provider uses the same Kira tool loop described for Ollama, including the
check on first use: files, commands, browser, Kira's Computer, questions, Team,
Research and goals, with the service's permission and approval checks. With
DeepSeek, Kira's tools always stay enabled: a chat's **Tools** option turned off
does not disable them. The model's internal reasoning is discarded and not
shown.

Attached images are sent only if the model selected in the catalog declares
vision; text-only models reject images.

Context compaction is managed by Kira: it estimates pressure from the model's
catalog, calibrates the byte/token ratio with the actual usage reported by
DeepSeek, and before an oversized request produces a summary with a tool-less
call, keeping the most recent tail and the original history intact. The summary
consumes account usage. An explicit context-too-large error allows one
compaction and a new attempt; requests with an uncertain outcome are not
repeated. You can also compact by hand from **Context and memory**.

### Interruption on incomplete JSON

If DeepSeek ends a response with an incomplete tool-call JSON, Kira discards
all the calls of that response, marks the turn as interrupted and records that
execution did not start. It does not retry automatically: check the tools
already completed in the same turn and continue with an explicit request.
Authentication, quota, rate-limit and server errors stop the turn with their
message.

### Use DeeperSeeker mode

In the DeepSeek panel enable **Use DeeperSeeker** to use a DeeperSeeker
instance instead of the account. Enter the **DeeperSeeker address** (for
example `http://127.0.0.1:4000`) and the **DeeperSeeker API key**, then press
**Save DeeperSeeker connection**. The key is saved in a private file of the
profile, with permissions restricted to your user, and is no longer shown nor
included in the status or in exported settings. The address must use HTTPS, or
plain HTTP only on this computer (`127.0.0.1`, `::1` or `localhost`), with no
credentials, query or fragments: the instance receives the key and the whole
chat context. If you change the protocol, host or port, enter the key for the
new server to enable the proxy. The proxy must already be running and reachable
from the Kira service.

Kira reads the catalog from the proxy and sends requests to its messages
endpoint. Tools, permissions and context remain managed by Kira; image support
and context capabilities are taken from the proxy's catalog when present. To go
back to the account, clear **Use DeeperSeeker** and press **Disable
DeeperSeeker**; the saved key stays in the profile.

## DeepSeek Web (experimental)

DeepSeek Web uses the `chat.deepseek.com` site session instead of the API. It
is a path derived from the web client, hence experimental and subject to
changes of the site.

### Connecting

In the **DeepSeek Web · direct access** panel paste the value of `userToken`
into the **DeepSeek web token (userToken)** field. To get it, open
`chat.deepseek.com` in your browser and look for `userToken` under Application →
Local Storage in the developer tools. Press **Verify and connect token**: Kira
saves it in a private file of the profile, verifies it with `chat.deepseek.com`
and shows the outcome. The token is sent only to that origin.

Then choose the **DeepSeek Web · experimental** provider and one of the two
exposed models: **DeepSeek V4 Flash (web)** or **DeepSeek Reasoner (web)**.
**DeepSeek Reasoner (web)** turns on the site's thinking mode (DeepThink);
**DeepSeek V4 Flash (web)** does not. The reasoning that the site shows appears
in the [Reasoning summary](#reasoning-summary) panel while the model works,
always separate from the answer. The catalog is defined in Kira because the
site does not offer a queryable model list.

This provider does not use the PKCE sign-in of DeepSeek Account, does not use
DeeperSeeker and does not call the account API: the two integrations are
independent and are disconnected separately.

### Tools over a text protocol

The site does not offer native function calling, so Kira mediates the tools
with a text protocol: the model writes a JSON call in a strict format, one per
message, and Kira parses it before executing anything. DeepSeek's DSML
wrappers, a single matching Markdown code block and `<tool_call>` tags are also
accepted; line breaks written directly inside long texts count as such, while
prose around the call is rejected. The notices that the site adds below replies
(such as "This response is AI-generated, for reference only.") are part of
neither the reply nor the call. If the call is malformed or names a tool that is
not registered, Kira asks for a correction that says where the call breaks, up
to two times in a row; a valid call resets the counter. If it is still invalid after two corrections, the turn ends
as interrupted without running any tool from that response, and the remote chat
is kept. Every execution goes through Kira's permissions, modes and approvals.

The browser (screenshots included) and web search, project tools, files,
commands and questions are available. **Kira's Computer** is not available.
Team and autonomous goals are not supported with this provider.

### Images

DeepSeek V4 Flash and DeepSeek Reasoner accept images on this path: Kira
normalizes the user's attachments and the browser screenshots requested by the
model, uploads them to the site's file endpoint, waits for processing and passes
the references in vision mode. The images are sent to DeepSeek under the
connected web account.

### Remote session and resumption

Kira reuses the same remote chat for all the messages of the same Kira chat,
with the same account and model, and saves the parent message identifier when
the site returns it. At the start of the remote session it sends its
instructions, the project context and the tool catalog in full; in later turns
it sends a compact request with the current state, and renews the full start if
the instructions, project memory, mode, permissions, settings or available tools
change. Tool loop continuations send only the new results.

If the site closes a request without producing any reasoning or reply (for
example because it is busy or limits the request rate, also with HTTP 429 or
5xx), Kira sends the same request again after 5, 15 and 30 seconds and shows it
in the activity: no tool ran and the remote chat did not change. The final error
reports only the type and codes of what the site signalled, never its text. If
instead the site ends the response before it is complete, or still does not
answer after the three new attempts, the turn ends as interrupted (the queue
pauses), no tool from that response runs and the remote chat is kept. On the next request, as after the Kira service stops during a
turn, the continuation restarts from the last confirmed message in the same
remote chat: the model receives an excerpt of the interrupted request and of the
tools already completed, with the instruction not to repeat them. If the remote
reference is missing or does not match the account and model, Kira opens a new
remote chat, without guessing which thread to use. It starts from Kira's
instructions, the project context and the current request; earlier messages
stay in Kira's history.

**Stop** cancels the current request right away and the turn is recorded as
cancelled.

### Disconnecting

**Remove web token** deletes the token from the profile. It does not close the
session on the site: for that, sign out of `chat.deepseek.com` in your browser.

## Claude Code · personal use (experimental)

This provider uses the Claude Code installed with Kira's optional extension and
the sign-in you have already done in Claude Code. It is intended only for your
own work on your own computer.

### Installation and sign-in

The extension is not part of any Kira package: neither the `.deb` packages nor
the Windows installer. Its library, `claude-agent-sdk`, also contains the
Claude Code executable, which Kira uses first; if the library does not contain
it, Kira uses `claude` on the `PATH`. Without the library the provider stays
unavailable even when `claude` is on the `PATH`: the status in **Models** says
so and points to this section.

**From source:**

```sh
uv sync --frozen --extra claude-code
uv run kira-desktop
```

A `uv sync` without `--extra claude-code` removes the support again.

**On your own native Windows installation:**

1. Close Kira and stop the background service from PowerShell:

   ```powershell
   & "$env:LOCALAPPDATA\Programs\Kira Desktop\kira.cmd" stop-service
   ```

2. In the same window, install the library into Kira's Python environment with
   the `uv` the installation keeps in `tools\uv.exe`:

   ```powershell
   $kira = "$env:LOCALAPPDATA\Programs\Kira Desktop"
   & "$kira\tools\uv.exe" pip install --python "$kira\runtime\Scripts\python.exe" "claude-agent-sdk==0.2.182" "opentelemetry-api>=1.45.2"
   ```

   The versions are those of the `claude-code` extra in `app\pyproject.toml`,
   inside the installation folder. Every Kira update installs its Python again
   with only the package's libraries, so it removes this one too: after an
   update, repeat steps 1 to 3 with the versions written in the new
   `app\pyproject.toml`.

3. Check that the library is present:

   ```powershell
   & "$kira\runtime\Scripts\python.exe" -c "import claude_agent_sdk; print(claude_agent_sdk.__version__)"
   ```

   The command prints the installed version. Start Kira, open **Models**,
   choose **Claude Code · personal use** and press **Refresh**: the model list
   appears, or the invitation to sign in described below.
   `& "$kira\kira.cmd" doctor` also reports the provider's state in its
   `claude_code` entry.

To remove the support, close Kira, stop the service as in step 1 and, in the
same window, remove the library:

```powershell
$kira = "$env:LOCALAPPDATA\Programs\Kira Desktop"
& "$kira\tools\uv.exe" pip uninstall --python "$kira\runtime\Scripts\python.exe" "claude-agent-sdk"
```

The Claude Code executable it contains goes with the library, and the provider
becomes unavailable again. The libraries installed with it (such as `mcp`)
stay in the environment, but Kira does not use them.

Kira has no sign-in button for Claude Code and does not read, save or forward
its credentials. If the model list reports that Claude Code is not connected,
open a terminal, run `claude` (Claude Code installed separately, which shares
the same sign-in), use `/login`, then press **Refresh** in **Models**. The
catalog and the effort levels are read from Claude Code without sending any
prompt; the status shows only the plan name.

**Do not distribute a Kira build with this provider enabled.** Anthropic's terms
ask those who build products on the Agent SDK to use API key authentication;
Claude Code's personal sign-in is acceptable only for your own use.

### Tools chosen by the permission

Kira starts Claude Code through a private launcher, with no user or project
settings, without the MCP servers configured in Claude Code and with no
`CLAUDE.md`: instructions and context are provided by Kira. The external MCP
servers you connect in Kira do reach Claude Code as well, through the
`kira.mcp_tools` tool (see
[Soul and knowledge](SOUL_AND_KNOWLEDGE.md#external-mcp-servers)). The project
permission decides which built-in tools are offered:

| Kira permission | Claude Code built-in tools |
| --- | --- |
| **Read only** | `Read`, `Glob`, `Grep` |
| **Project write** | the above plus `Edit`, `Write`, `NotebookEdit` |
| **Trusted host** / **Full access** | the above plus `Bash`, `WebFetch`, `WebSearch` |

Sub-agents and other built-in tools are not offered. Anything not in the list
is denied, and a check before every tool blocks file paths and patterns that
leave the project, except with **Full access**; with **Project write** it also
blocks writes to Git metadata (`.git`, a `HEAD` file or a folder that holds one),
like Kira's write tool. This check covers the file
tools: a command launched with `Bash` runs as your user and can reach the rest
of the system, without the write block Kira applies to its own commands.

Claude Code's operations appear in the chat as receipts with the same localized
labels as the other providers (**Reading the file**, **Writing the file**,
**Searching text**…) with the path, pattern, URL or search; an unknown native
tool stays literal as **Claude Code · <Tool>** and the native name is always in
the row's original data. A `Bash` command is shown as it really is, without the
shell wrapper, as with the other providers. When Claude Code writes the
command's short `description`, Kira keeps it beside the command (up to 512
characters) and the receipt shows it as the label, reduced to one line of at
most 80 characters, with the real command always beneath it; this also holds
for chats recorded earlier, where the description is in the tool's original
data. Kira records the operations and the artifacts of written files, without
re-running anything. Details are in
[Chat and tools](CHAT_AND_TOOLS.md#commands).

Background commands are not available: Claude Code terminates with the Kira
run, so a command must finish within the `Bash` time limit. Claude Code's
automatic per-folder memory is disabled: memory is managed by Kira with
**Project memory**, the chat notes, the cross-chat excerpts and the **Research**
registry, where the model can propose records that you decide whether to accept.

### Kira tools, browser and images

Kira's tools (assistant, history, Knowledge, Research, project tools, goals,
browser, Computer and questions) reach Claude Code through an internal MCP
server called `kira`; if Claude Code reports that server as not connected, the
turn stops. Kira's browser and Computer are offered under the same conditions as
with the other providers: browser enabled in the chat, Kira tools active, chat
not a member of a Team. A successful screenshot or Computer observation goes
back to Claude Code as a PNG image (at most 2 MiB); if the image delivery
fails, the operation reports an error and the screenshot stays in the private
artifacts. Claude Code keeps those images in its own session transcript.

You can attach up to four PNG images to the request: they are sent with the
message of the current turn. Images from previous turns are not resent after a
provider change and the portable history remains text-based.

Team is not supported with this provider.

### Session, interruption and results

The Claude Code session is the chat's native reference and is resumed on every
turn; after a provider change the first turn receives Kira's portable history.
If a resumed session first reports a separate event (for example the notice of
a background command stopped with a previous run), Kira records a notice and
keeps waiting for the actual response. **Stop** sends an interruption and waits
up to 15 seconds for Claude Code's terminal result.

### Usage and resources with Claude Code

For every turn, **Usage and resources** shows the turn's tokens, those of the
last request (that is, the current context occupancy) and the model's context
window reported by Claude Code. The input includes the tokens read from and
written to the prompt cache, with the non-cached share shown separately. The
cost estimate that Claude Code computes for itself is not shown.

The **Account usage** panel shows the plan limits that Claude Code itself
reports during runs: the 5-hour session window and the weekly one, with the
available percentage, the reset time and the time remaining, plus the extra
usage status. They are the same values as Claude Code's usage indicator. Kira
does not query any service on your behalf and does not run inference to refresh
the view: without a recent turn the measure stays the one from the last run
(the date is always shown) and an already reset window is shown as cleared.
Address, organization and plan are not part of the measure and are not shown.

While Claude Code is selected, a line below the chat summarizes the last measure
received in this Kira session (**Claude plan · session X% · week Y%**) with the
**Details** button; it appears after the first turn or after a **Refresh** of
the panel. **Open claude.ai** opens your account's usage page in the browser.

Claude Code does not provide Kira with a public reasoning summary.

## Google Cloud · Vertex AI

The **Google Cloud · Vertex AI** (`google_cloud`) provider lets you run native
Google models and Vertex AI Partner models using the credits or billing balance
of your Google Cloud project, with full tool execution handled by Kira, vision
support and public reasoning summaries.

### Connection and Isolated Multi-Account

In **Models → Google Cloud** you can choose between two authentication modes:

1. **Google Cloud CLI (ADC / OAuth2) + Isolated Multi-Account**:
   - **Read-only WSL2 / Linux system account (`id: "system"`)**: if the host
     system already has a `gcloud` configuration
     (`~/.config/gcloud/application_default_credentials.json`), Kira detects it
     in **read-only** mode (showing email and `project_id` with a **WSL2 System**
     badge), without ever modifying it or disconnecting other tools bound to
     `gcloud`.
   - **Add / Switch Google account (isolated in Kira)**: pressing **Add / Switch
     Google account** starts a local **OAuth2 PKCE loopback** flow
     (`prompt=select_account consent`) that opens the Google account chooser in
     your browser. The token is saved exclusively inside
     `~/.config/kira/google-cloud/account.json` (`0600` permissions).
   - **Project detection and automatic API enablement**: upon completing OAuth
     sign-in, Kira queries `cloudresourcemanager.googleapis.com` to detect the
     account's active `project_id` and automatically enables the **Vertex AI API
     (`aiplatform.googleapis.com`)** via `serviceusage.googleapis.com`.
   - **One-click account switching**: the saved account chips in the panel let
     you switch immediately between any added Google account and the read-only
     WSL2 system account, automatically updating the associated `project_id`.

2. **API Key (Google Cloud / Gemini API)**:
   - You can enter an API key (`AIza...`) stored privately (`0600`) and
     automatically redacted from logs and exports.

### Supported models and region (`global`)

In **Vertex AI region (Location)**, enter `global` or a Google Cloud region
such as `europe-west1`. Kira uses this name to select Google's endpoint. If a
saved region is invalid, choose a region and save it before starting a chat.

The built-in catalog exposes:

- **Native Google models on Vertex AI** (active out of the box with Google Cloud
  credits, Free Trial or pay-as-you-go billing on the `locations/global`
  endpoint):
  - `gemini-4-carbon`, `gemini-4-argon`, `gemini-4-neon`, `gemini-4-hydrogen`
    (**Gemini 4**; `argon` is an alias of `gemini-4-argon`). On Vertex AI,
    Carbon and Neon are offered to verified enterprise customers only: if the
    project has no access (`403`), Kira continues with Argon or Hydrogen. On the
    Gemini API, `gemini-4-argon` is served by `gemini-4-carbon` from
    December 15, 2026.
  - `gemini-3.1-pro-preview` (**Gemini 3.1 Pro · Preview**)
  - `gemini-3.8-flash` (**Gemini 3.8 Flash**)
  - `gemini-3.5-flash` (**Gemini 3.5 Flash**)
  - `gemini-3.5-flash-lite` (**Gemini 3.5 Flash-Lite**)
  - `gemini-3-flash-preview` (**Gemini 3 Flash · Preview**)
  - For Gemini 3.x and 4 models, Kira automatically configures
    `thinkingConfig.thinkingLevel` (`LOW`, `MEDIUM`, `HIGH`, and `XHIGH` on
    Gemini 4 Neon and Hydrogen) and streams public reasoning summaries. Gemini 4
    thinking cannot be turned off, so **off** is not offered there (`includeThoughts: true`). If a regional endpoint
    (`us-central1`, `europe-west1`) returns `404`, Kira automatically falls back
    to the `global` endpoint.
- **Vertex AI Partner Anthropic Claude models** (`claude-opus-5-5`,
  `claude-sonnet-5-5`, `claude-opus-4-6`, `claude-sonnet-4-6` via
  `:streamRawPredict`; 1M-token context and up to 128K output tokens):
  - The reasoning level is sent as adaptive thinking with
    `output_config.effort` (`low` to `max`, `xhigh` on the 5.x models); Claude
    4.7 and later take no `temperature`. Claude Opus 5.5 cannot turn thinking
    off, so **off** is not offered and a saved **off** runs at `low`; on Claude
    Sonnet 5.5 **off** keeps thinking only between tool calls. Earlier models
    keep the thinking budget.
  - Unlike native Google models, third-party models in the **Vertex AI Model
    Garden** default to a `0` quota
    (`global_online_prediction_requests_per_base_model`) on Google Cloud.
  - To use them on your Google Cloud project you must:
    1. Open **Google Cloud Console → Vertex AI → Model Garden**, open the Claude
       model card and click **Enable / Request Access**, accepting the Anthropic
       Marketplace Partner terms;
    2. Have a full Google Cloud billing account (initial promotional *Free Trial*
       credits do not cover third-party Marketplace partner models) and verify
       that the
       `aiplatform.googleapis.com/global_online_prediction_requests_per_base_model`
       quota is greater than zero in **IAM & Admin → Quotas**.
- **Custom models**: in the **Custom models** field you can add any additional
  comma-separated Model Garden model ID.

### Account pool and model continuity

The connected Google accounts you have not excluded form a **pool**: Kira
alternates them from one request to the next and, when one temporarily runs out
of quota for the model (HTTP `429`), continues with another. Each account uses
its own Google Cloud project and billing. **Exclude selected account from
Kira's pool** removes an account from the rotation.

**Model continuity on 429 quota limits**, in the same panel, decides what
happens when the quota stays exhausted on every account:

- **Switch automatically to another Gemini model (3.1 Pro, 3.8 Flash)**
  (default): Kira may complete the request with another model, from
  `gemini-4-carbon` to `gemini-4-argon`, from `gemini-4-argon` to
  `gemini-3.1-pro-preview` and then to `gemini-3.8-flash`, from `gemini-4-neon`
  to `gemini-4-hydrogen`. The same step
  happens after a read timeout and after an empty response or one blocked by
  the provider's filters.
- **Always wait for the selected model (e.g. Gemini 4 Argon)**: Kira does not
  change model; it waits for the quota to recover and retries in rotation on
  the pool's accounts.

Every account or model switch is reported by a **NOTICE** in the chat and
applies to that request: the model selected for the chat does not change. A
retired identifier (`gemini-3-pro-preview`, `gemini-2.5-*`, retired on Vertex AI
on October 20, 2026) is also served by the model that replaces it when Google
answers `404`.

## Kira Cloud

**Kira Cloud** (`kira_cloud`) is the optional Kira Desktop service that makes
AI models available ready to use inside the application: you do not need
accounts with other providers or API keys. It requires an account on
[kiradesktop.com](https://kiradesktop.com) with an active plan. Everything
else in Kira Desktop stays free and usable with the other providers described
in this guide.

### Sign-in

In **Models → Kira Cloud** press **Sign in or sign up in the browser**: the
browser opens the kiradesktop.com sign-in page, you confirm linking the device
and the application is connected. **Your password is never typed inside the
application.** Alternatively press **Sign in with a token**, paste the link
token found in your account Console and press **Link**. The same panel also
opens from the **Sign in to Kira** card at the bottom of the sidebar and from
**Sign in to your Kira account** in the provider's status line.

On your computer Kira keeps only the device link token, in a local profile
file readable only by your user (`0600`). You can disconnect the device from
the application (**Sign out**) or from the Console, which also lets you
regenerate the token: in that case the application reports the session as
expired and asks you to sign in again.

### Plan, monthly quota and limits

With a Kira Cloud subscription you have a **monthly quota**, shown as a
percentage: it covers all Kira Cloud models and each model uses a different
part of it. On top of that **Kira Eco** has **free use every day**, up to a
limit, which does not touch the monthly quota and starts again at midnight
(Italian time). There are no euro amounts or per-token prices: you only see
how much you have used.

The **Kira Cloud** panel (**Kira Cloud · Account and monthly quota**) shows
the active plan, the **monthly quota** (how much you have used and the renewal
date), **Kira Eco today** and the plan limits, that is how many requests you
can have in progress at once and how many per minute. **Refresh** updates the
account, usage and model catalog. If the catalog is unavailable, a warning
tells you when Kira is showing cached models. **Manage your plan in the Console** takes you to your account
page through a single-use link, without asking for your password again. The
account card at the bottom of the sidebar shows plan and quota (for example
**Kira Start · quota 37%**); a click on the card opens this panel.

If you see **Plan suspended**, your account is still connected. Quota and
credit stay hidden while the plan is suspended. Select **Manage your plan in
the Console** to check your renewal. In Kira Terminal, open `/usage` and press
**C** to open the Console. Once your plan is active again, select **Refresh**
in the Kira Cloud panel or reopen `/usage` in the terminal.

With Kira Cloud enabled and your account connected, Kira Desktop and Kira
Terminal check the catalog every 15 minutes and on resume. The Kira Cloud
panel and the terminal’s `/model` command show the last update in local time.
If a refresh fails, the previous timestamp remains visible. Reopen the
terminal picker to see fresh data without interrupting an ongoing selection.

If the first attempt fails, press **Esc** in the terminal and retry with
`/model`. If Kira has already loaded the catalog, you can still browse the
last available list. To check for outages, open
[Service status](https://status.kiradesktop.com/en/) in the Kira Cloud panel.
The link works even when you’re signed out.

If the updated catalog no longer includes your chat’s model, Kira asks you
to choose another one before sending the message. In scripts,
`MODEL_UNAVAILABLE` means you need to choose a different model with `--model`.

Under the composer, to the right of the permissions line, a line reads
**Monthly quota 37% · Kira Eco today 12%**: it turns amber from 80% and red
when the quota is used up. Its tooltip explains what uses more (long texts,
files, images and the agent); a click opens a panel with the two bars, the
renewal date, the part used by **This chat** (for example **This chat: 0.4% of
the quota**) and the quota protection. **Usage** also gives this chat's and
the last request's share of the quota.

A notice appears above the composer when needed:

- **You have used 80% of the monthly quota**: it offers **Switch to Kira
  Eco** for simple requests; the **×** closes it until next month.
- **The monthly quota is used up**: the other Kira Cloud models stop until
  renewal, with no automatic charges. Kira Eco remains with today's free use;
  if Kira Local (preview) is on and has at least one model on disk, the notice
  also offers **Use Kira Local (preview)**.
- **Today's Kira Eco is used up**: Kira asks whether to **Continue with the
  monthly quota** (Kira Eco goes on using the quota, until its free use starts
  again) or **I'll wait until tomorrow** (nothing is sent).
- **Today the quota protection stopped Kira Cloud**: the protection, on by
  default, limits how much of the monthly quota can be used in one day; the
  other models resume the next day. It can be turned off in the Console
  (**Open the Console**).

In the meantime you can keep working with any other provider.

An app linked to a service that does not count by quota yet still sees the
**credit** as before: the month's AI credit available and used in the account
currency, **This chat: 0.02 €** under the composer (below a cent **< 0.01
€**), and requests that stop when the credit runs out.

### Models

The catalog is read from the service and may change over time. For each model
the application shows the context window, capabilities (tools, images,
reasoning, image creation, voice) and **how much of the monthly quota it
uses**: one to four dots (**light**, **medium**, **high**, **very high**) and
the estimated messages in a month, from a new chat to an ongoing chat (for
example **~300–1,100 messages a month**); for the models that create images
**about N images a month**, for voice models **about N hours a month**. Kira
Eco is shown in green with its free use every day. These are the service's
estimates with a typical request: long texts, files, images and the agent use
more. The **Lightest usage** and **Highest usage** sort orders follow the same
measure. With a service that still counts in credit the price appears
instead: per million tokens, an indicative cost per image, or per minute or
per 1,000 characters for voice models. Descriptions follow the interface
language. You can choose a different model
for each chat, switch it mid-conversation and use several models in parallel
in different chats, within the plan's simultaneous request limit. `kira-auto`
and `kira-eco` are two quick choices: a balanced model for everyday work and a
light one, with free use every day.

For each model the catalog also says whether whoever runs it may keep the data
after the answer: **Zero data retention** (Kira Cloud sends requests only to
servers that do not keep text, images or audio after the answer), **No zero
data retention**, with the period in brackets when declared, or **Not
declared**. Kira shows the catalog's words in the model list, on the cards
and on the line under the composer; the **Zero data retention** filter keeps
only the models that do not keep data. When the catalog does not say, Kira
shows nothing.

### Tools, context and reasoning

Tools are executed by Kira under the project's permissions, mode and
approvals, as with the other providers managed by Kira. The chat context is
maintained and compacted by Kira according to the chosen model's window. With
models that provide it, the reasoning summary appears in the chat. The
reasoning levels are those Kira Cloud lists for each model: **off** appears
only where reasoning can be turned off, and a saved level the model does not
accept runs at the nearest one it does.

### Images: creating and editing

Some models in the catalog create and edit images. Their cards read **Creates
and edits images** (or **Creates images from a description**, when the model
does not accept images as input) and show about how many images the monthly
quota allows. They
are used like any other model: choose the model in the chat and describe the
image you want.

- **Create.** Write the description and send. If the request names a standard
  format (for example `16:9`, `1:1`, `9:16`, `4:3`), Kira passes it to the
  model as the image's aspect ratio; if the model does not offer it, the
  closest format is used.
- **Edit an image of yours.** Attach the image (up to four, or fewer if the
  model accepts fewer: Kira then tells you before sending) and write what to
  change: the attached images are the reference of the request.
- **Keep editing.** Without new attachments, the next request in the same chat
  starts from the last generated image: you can write "make it brighter" or
  "add the logo at the top". To start from scratch, open a new chat.

Every request must say in full what you want: the model sees the reference
images, not the earlier messages of the chat. With models that do not accept
images as input, each request is therefore independent of the others.

The image appears in the answer, with an **Open** button. When the project
allows writing and the request runs in **Execute** mode, the original file is
saved in `generated_images/` inside the project folder and registered among
the artifacts. Otherwise (read-only project, **Plan** or **Review** mode) it
stays in Kira's private data and still opens from the chat. The preview shown
and the image reused as a reference are a private PNG copy, reduced when
needed to 2048 pixels on the long side.

An image model receives only the request you have just written and the
reference images: it does not receive the earlier messages of the chat, the
agent instructions, the project context or the tools, and it neither reads
nor changes files. Every image uses part of the monthly quota; the part shown
is the one the service reports at the end of the answer. Generation can take
up to a few minutes. When the service reports that the image was not created,
the quota is not touched. Kira repeats on its own only the requests the
service declares failed because it was overloaded; in every other case it
**does not repeat the request**, so as not to use the quota twice: you decide
whether to send it again.

### The picture editor

Under every image created by Kira Cloud, next to **Open**, there is **Edit**.
In a Kira Cloud chat it is also on your photos: on the one attached in the
composer, before sending (next to **Remove**), and on those of messages
already sent. It opens the editor in place of the chat (the sidebar stays,
reduced to its icons); **Back to chat** or **Esc** closes it. If you painted an
area you have not sent yet, Kira asks before leaving it.

- **At the top**: the model that will make the edit, with the data retention
  label the catalog gives for that model: on hover the explanation shows, as
  under the text field, and in a very narrow window the shield stays, with the
  words and the explanation on hover. In the model list every model has its
  shield and words in a column, as in the chat's list; **Before** and **After**
  to compare
  the chosen version with the one it started from; **Save a copy…** to save it
  as PNG wherever you choose.
- **On the left, the tools**:
  - **Describe**: write what to change; the model redoes the picture starting
    from this one.
  - **Style**: choose a style (Watercolor, Comic, Oil painting, Pencil, Neon,
    Pixel art, 3D clay, Photorealistic) or write your own; **Keep the
    composition** asks not to move the elements.
  - **Select**: paint the area to change with the brush and write what goes
    there. **Eraser** removes parts of the selection, **Undo stroke** the last
    stroke, **Clear selection** the whole area.
  - **Erase**: brush over what you want to remove; the text is optional.
  - **Format**: choose the new format; the preview shows the areas the model
    fills.
- **At the bottom**: **+** adds reference images, then the text field and
  **Edit · about X% of the quota** with the estimate of the quota it will use.
- **On the right, Versions**: the original and every edit, with its tool and
  the share of the quota it really used. The chosen version is where the next edit starts from.

The tools a model does not have stay visible but off, with the reason: **Not
yet tested with this model**, **This model does not accept images** or **This
model accepts only one image**. Kira proposes the model that created the
picture when it can edit it, otherwise Nano Banana 3 (also for your photos).
The model chosen in the editor becomes the chat's model.

With a photo of the composer, the first edit sends it with its message and
takes it out of the composer, so it does not leave twice. In a new chat, not
saved yet, the first edit also saves the chat, as the first message does,
with the model chosen in the editor; if the chat is not saved the edit does
not start and the photo stays in the composer. Among the versions
the original is **Original · your photo**. A photo larger than 2048 pixels on
its long side reaches the model reduced, together with the painted area, and a
line says so: with **Describe**, **Style** and **Format** the new picture has
the model's resolution, which is lower; with **Select** and **Erase** the rest
of the photo keeps its full resolution and only the changed area has the
model's. A very detailed photo is reduced further until the edit's images fit
the limits. Where the photo is transparent, the transparency stays. If Kira
reduced the photo to attach it (the card says “reduced from …”), the original
of the edits is the photo as Kira saved it: “full resolution” and **Save a
copy…** have that size, not the size of the file on your computer, which never
changes. Reference images added with **+** are reduced the same way, as much as
needed to fit the edit's 16 MiB.

Every edit is an ordinary message of the same chat: its text is the tool's name
and its fixed sentence with your words, in the interface language, and its
images are explicit attachments (at most four and 16 MiB in all). **Describe**
and **Style** send the chosen version; **Select** and **Erase** also send a copy
of it with the area highlighted in magenta, which only the model sees;
**Format** sends the version placed on a canvas of the new format, and the
format travels as an explicit choice, never read from the text. Selections,
highlighted copies, reduced copies and canvases are prepared on the computer,
among Kira's private copies in `image-attachments/`, and cannot be edited in
turn. When the answer arrives, Kira puts the
original pixels back outside the area (or in the canvas frame): only what you
marked changes. If the model also redrew the rest, Kira keeps its picture and
says so: "The model also changed the rest: I kept its picture". The original
is never changed.

The estimate before sending ("about") counts the picture and every image
sent; the real share is the one the service reports at the end of the answer,
and it appears in the versions. If the model refuses the request under its
content rules, the monthly quota is used up, the quota protection stopped it
for today or the model is not available, the editor says so in words. If the
model does not deliver the picture the quota is not touched and Kira does not
retry on its own: **Try again** is a new request and uses the quota again.
With a service that still counts in credit the editor shows euro amounts
instead of the quota.

With Kira Cloud off the editor still opens, but nothing is sent: the line
**Kira Cloud is off** offers **Turn on Kira Cloud**.

With the keyboard, **Tab** moves between controls, **Enter** and **Space**
press them and **Esc** goes back to the chat. **Describe**, **Style** and
**Format** work entirely from the keyboard; the brush of **Select** and
**Erase** works with a mouse, a pen or touch.

### Voice: text read aloud

Some catalog models are **voice models**: they read aloud the text you write
and answer with audio. In **Models** you find them with the **Audio** filter;
in the chat's model picker they carry a wave icon. They are used like the other
models: choose the model in the chat and write the text to read.

With a voice model, the **Voice** bar appears under the message. It shows only
the controls that model offers, as the catalog declares them:

- **Voice**: the list of voices, with language and gender where known. Some
  voices read any language, others only their own: with many voices you can
  filter them by language. Some models have a single voice, their default one.
- **Language**: for the models that let you set it; **Automatic** leaves it to
  the model.
- **Speed**: a slider within the model's limits.
- **Style directions**: a sentence such as "calm and warm tone, slow pace".
- **Expressions**: a palette of pauses, sounds, emotions and delivery that Kira
  inserts into the text **in that model's own syntax** (for example `[pause]`,
  `<laugh>` or `<whisper>…</whisper>`), at the cursor or around the selected
  text. Some models also accept directions in your own words.
- **Dialogue**, only for the models that support it: two voices, A and B, that
  take turns. Write one line per turn, "A: …" and "B: …"; a direction for a
  single line goes in brackets, for example "B (surprised): Is it you?".

Under the bar you see the characters used against the model's maximum, the
**estimated quota** (for example **about 0.3% of the quota**) and the
approximate duration. The estimate appears at once; after a short pause in
typing Kira asks Kira Cloud for its own estimate, which holds nothing and does
not use the quota. For models whose usage depends on the length of the audio
the estimate is approximate ("about"). Expressions and style directions
**count as text**. For a long audio Kira asks for confirmation before sending
("This audio will use about … of the monthly quota"). With a service that
still counts in credit the estimate and the confirmation are in euro
(confirmation above 0.10 € per message).
A text longer than the model's maximum is not sent: Kira asks you to split it
into shorter messages.

The answer is a **player** in the chat: play, pause and resume, **Save as…** to
keep a copy wherever you want. Under the player there are the receipt (voice,
characters, share of the quota really used, as the service reports it) and the
label **AI-generated synthetic voice**.
When the project allows writing and the request runs in **Execute** mode, the
file is saved in `generated_audio/` inside the project folder and registered
among the artifacts, like pictures in `generated_images/`. Otherwise
(read-only project, **Plan** or **Review** mode) it stays in Kira's private
data and can still be played from the chat. The WAV file carries the
"AI-generated synthetic speech" marking in its metadata: it is lost if you
convert the file to another format.

Playback needs no extra components: on Windows it uses Python's `winsound`
module, on Linux the first program available among `pw-play` (PipeWire),
`paplay` (PulseAudio) and `aplay` (alsa-utils). If none is present, Kira says
so: save the file and open it with another player.

A voice model only reads: it receives just the text of the message and the
choices of the **Voice** bar, not the earlier messages, the agent instructions,
the project context or the tools. You can alternate it with text models in the
same chat: a text model chosen afterwards knows that the text was read aloud.
Voice cloning and reference audio are not available. If the catalog gives a
model a **free lane**, when it is available the audio does not use the quota
and the receipt says so; the estimate always shows the full usage. As with images, Kira repeats on its
own only the requests the service declares failed because it was overloaded.

### What is sent

Kira Cloud receives the content of the requests you send (text, files and
images you choose to attach, generated images reused as a reference, tool
results, text to read aloud and the choices of the **Voice** bar) in order to
generate the answer, and the interface language.
Your project files, memory and settings stay on your computer. The full
policy is at [kiradesktop.com/en/privacy](https://kiradesktop.com/en/privacy).

## OpenAI-compatible endpoint

The **OpenAI-compatible endpoint** provider (`openai_compatible`) connects Kira
to a local model server that speaks OpenAI's Chat Completions: **llama-server**
(llama.cpp), **LM Studio**, **Jan**, **vLLM** and similar servers. Kira neither
starts nor downloads the server: you start it, with the model you want.

### Connecting

The provider is **off by default**: the Hub shows it as "OpenAI-compatible
endpoint · Off" and Kira contacts no server until you turn it on with the switch
in **Settings → Connections → OpenAI-compatible endpoint** or with **Enable
provider** in the Hub. When it is on and no server answers at the address, Kira
says so in a translated message ("No server answers at …"): start the server or
change the address.

In **Settings → Connections → OpenAI-compatible endpoint**:

- **Base address**: `http://127.0.0.1:8080/v1` by default, llama-server's
  address. LM Studio usually uses `http://127.0.0.1:1234/v1`. `http://` is
  accepted only for this computer (`127.0.0.1`, `::1`, `localhost`) and private
  networks (`10.x`, `172.16-31.x`, `192.168.x`); any other server needs
  `https://`. The address cannot contain credentials or parameters.
- **Key (optional)**: only if the server requires one (for example
  `llama-server --api-key`). It is saved in Kira's private profile
  (`$XDG_CONFIG_HOME/kira/openai-compatible/account.json`, mode `0600`),
  redacted from the logs and never shown: the panel only says whether one is
  saved. A blank field keeps the key when the protocol, host and port stay the
  same. Changing any of them clears the old key. Enter the new server's key if
  it requires one. **Remove key** deletes the saved key.
- **Context window when the server does not report one**: see below.

**Save endpoint** applies the changes; then refresh the catalog in **Models →
OpenAI-compatible endpoint**.

### Models and context window

Models come from `GET /v1/models`. The context window is, in this order:

1. the one the server reports: for llama-server
   `default_generation_settings.n_ctx` from `/props` (the context of each slot,
   chosen with `-c` and `--parallel`), for vLLM `max_model_len` from
   `/v1/models`;
2. the **Context window** set in the settings;
3. otherwise **4,096 tokens**, declared as "assumed" in the **Context and
   memory** panel.

If your server has a larger window and does not report it (LM Studio, Jan), set
it in the settings: with 4,096 assumed tokens Kira compacts very early.

### Context and compaction

As with Ollama, the chat has a context managed by Kira, compacted **before** the
window fills up: same tiers, same guarantees and the same **Context and memory**
panel (see [Context, window and internal
reasoning](#context-window-and-internal-reasoning)). The threshold is the same
setting, **Local model compaction threshold**, shared by Ollama and this
provider; the **Compact local model chats** switch turns it off for both. Kira
calibrates its estimate with the answer's `usage.prompt_tokens`. If the server
still rejects a request because the context is full (llama-server:
`exceed_context_size_error`), Kira compacts and sends it again once. With
compaction off, older tool results are shortened as with OpenRouter.

### Tools

Kira's tools go in the request's `tools` field and are verified on first use
with the same side-effect-free probe as Ollama (`kira_probe`). If the server
rejects the `tools` field, the chat shows a **NOTICE** saying so and continues
without tools. The most common case is **llama-server started without
`--jinja`**: tools only work with `--jinja` and a model whose chat template
supports tool calls. Attached images are not supported; Browser screenshots
reach the model only when llama-server's `/props` declares vision.

### Reasoning, settings and limits

- The reasoning the server sends (`reasoning_content`, for example with
  `--reasoning-format`) appears in the **Reasoning summary**. Kira offers no
  reasoning levels: they depend on how you started the server.
- The chat can save **temperature** and **seed**; there is no **Requested
  context** (`num_ctx`), because the server decides the window.
- Kira asks for `stream_options.include_usage` to receive token counts; if the
  server rejects an optional field (`stream_options`, `temperature`, `seed`,
  `response_format`) the request is sent again once without them.
- A server still loading its model (HTTP `503`) is retried after 1.5, 3.5 and 7
  seconds.
- With a server on this computer or a private network, the local models' **longest
  wait without data** and **maximum length of an answer** apply, with progress on
  the status line (see [Long answers](#long-answers-wait-progress-and-cap)); with
  a remote `https://` server Kira waits 600 seconds without data and asks for at
  most 16,384 tokens per answer.
- Teams and attached images are not available with this provider yet.

## Claude API

The **Claude API** provider (`claude_api`) uses Claude models straight from
Anthropic's API, through Anthropic's official Python library (`anthropic`),
always streaming. It is paid per use with the API credits of Anthropic's
Console; the API credits included in the Claude Max, Ultra and Team plans work
too.

### Connecting

The provider is **off by default**: the Hub shows it as "Claude API · Off" and
Kira does not contact Anthropic until you turn it on with the switch in
**Settings → Connections → Claude API** or with **Enable provider** in the Hub.

Credentials, in this order:

1. the **key saved in Kira** in the **Anthropic API key** field (**Save** /
   **Remove**). It lives in Kira's private profile (`claude-api/account.json`,
   permissions `0600`), is redacted from logs and never shown;
2. otherwise what Anthropic's library finds: the `ANTHROPIC_API_KEY` (or
   `ANTHROPIC_AUTH_TOKEN`) variable of the service's environment, or the
   sign-in made with `ant auth login`.

The panel's status line says **which** credential the requests use (never its
value), how many models it found, or the error, translated. With no credential
at all it says "Not configured", without a yellow warning. The **Create a key
in the Console** button opens `https://platform.claude.com/keys/api-keys`.

If an installation lacks Anthropic's library, the provider says "Anthropic's
library is missing: update Kira" and the service still starts.

### Models

Models come from `client.models.list()`: the name is `display_name`, the
context window `max_input_tokens`, the largest answer `max_tokens`; the way the
model thinks, its effort levels and image input come from the model's
`capabilities` and, when those are missing, from the same rules as Claude on
Vertex AI. In the selector a model reads "Claude API · Claude Opus 5.5". The
default model is `claude-opus-5-5`.

### Reasoning and effort

- **Opus 5.5** (and Fable): thinking is always on. Choose the effort (`low` …
  `max`); the default is `medium`. A chat set to "off" uses `low`.
- **Sonnet 5.5**: "off" becomes `thinking: between_tools` (the model thinks
  only between one tool call and the next); effort goes up to `high`.
- **Haiku 5.5** and the other models: as Claude on Vertex AI ("off" turns
  thinking off).
- The thinking summary (`display: "summarized"`) appears in **Reasoning
  summary**.
- Kira never sends `temperature`, `top_p` or `top_k` (API version 2026-10-21
  refuses them: the chat cannot save them) and leaves `tool_choice` on `auto`.

### Answer length

Each answer may reach the model's largest output, **at most 64,000 tokens**,
reduced by Kira's output length limit (about 4 bytes per token). With streaming
long answers do not time out; 64,000 tokens is the starting point Anthropic
gives for long agentic turns, and it is enough to write a large file with
`write_file`.

### Tools

Kira runs the tools, with the project's permissions and approvals. Every tool
has `eager_input_streaming`: the input arrives while the model writes it, and
the status line shows "The model is writing with write_file (path) · N
characters". Kira reads the input as strict JSON and checks it against the
tool's schema **before** running it: an incomplete or invalid input is not run,
and Claude receives an `is_error` result with `INVALID_JSON` so it can try
again. When the answer stops at `max_tokens` or with a refusal, none of that
answer's tools run.

### History, cache and compaction

Opus 5.5, Sonnet 5.5 and Fable bind every thinking block to the conversation
that produced it: `system`, tools and earlier messages must come back
identical, byte for byte. So the chat keeps **its own append-only history**:

- each message goes to the API once and then stays as it was; thinking blocks
  come back identical, with their signature, in tool rounds and later turns;
- the history is saved with the chat's context state (the **Context and
  memory** panel), in its own format (`claude_messages_v1`);
- the stable context (project instructions, notes) opens the history; when it
  changes, the new version is added in the next turn instead of rewriting the
  start; the turn context stays in the history, as it was sent;
- every request asks for `thinking.block_binding.prefix_mismatch_behavior =
  "drop_block"` (beta `thinking-binding-controls-2026-08-01`): if something
  changes anyway, the API drops that reasoning instead of refusing the request,
  and every drop (`input_transformations`) goes to the service log.

The cache uses at most four breakpoints (system, last tool, end of the previous
answer, end of the request), lasting 5 minutes or 1 hour depending on the
pause, like Claude on Vertex AI and OpenRouter.

**Compaction** uses the same threshold as Claude on OpenRouter: 1.8 times the
window in characters, at most 360,000, that is **120,000 tokens** for Opus 5.5
(1M window), never more than half the window. It happens only between turns,
never in the middle of a tool round: Claude summarizes the history (reading it
from the cache) and the history starts again from the stable context plus the
summary. With Opus 5.5 a 120,000-token request costs about $0.024 read from the
cache, $0.48 uncached, $0.60 written to the 5-minute cache ($0.96 to the 1-hour
cache), plus the output at $20 per million tokens. **Compact now** in **Context
and memory** starts it by hand.

### Errors and refusals

API errors become translated messages, never the library's English text: an
invalid key (401), **"API credit used up: it renews with your plan, or you can
top it up in the Console"**, the organization's spend limit, too many requests
(429, with the wait from `retry-after`), usage growing too fast (ramp limit),
overloaded servers (529), model not found (404). The library retries by itself
at most twice; Kira adds no retries of its own.

When Claude declines to continue (`stop_reason: "refusal"`), the chat says so
with the category and explanation from `stop_details`, and none of that answer's
tools run. **Server-side fallback** (switching automatically to another model
when one refuses) is **not enabled**: it would change model mid-chat, Opus 5.5's
reasoning would be dropped, the append-only history would become more fragile,
the request would be billed at the other model's price, and Haiku 5.5 does not
offer it.

### Costs

Kira computes the cost of each request from Claude's `usage`, in dollars per
million tokens:

| Model | Input | 5-minute cache write | 1-hour cache write | Cache read | Output |
| --- | --- | --- | --- | --- | --- |
| Opus 5.5 | 4 | 5 | 8 | 0.20 | 20 |
| Sonnet 5.5 | 2 | 2.50 | 4 | 0.10 | 10 |
| Haiku 5.5 (up to 100K input) | 0.10 | 0.125 | 0.20 | 0.01 | 0.50 |
| Haiku 5.5 (over 100K) | 0.50 | 0.625 | 1 | 0.05 | 2.50 |
| Fable 5.2 | 8 | 10 | 16 | 0.20 | 40 |

### Limits

- Team is not available with this provider yet.
- Attached images go to Claude as image blocks; Browser screenshots stay in the
  chat's history.

## Kira Local (preview)

The **Kira Local (preview)** provider (`kira_local`) runs the models that
**Ollama** has already downloaded on this computer, with **llama-server** from
[llama.cpp](https://github.com/ggml-org/llama.cpp). Unlike the
OpenAI-compatible endpoint you start nothing yourself: Kira downloads the
engine, starts llama-server when needed and stops it. It is a preview and is
**off by default**.

### Turning it on

In **Settings → Connections → Kira Local (preview)** turn on **Show Kira Local
(preview) in the model selector**. From then on "Kira Local (preview)" appears
in the model selector and in **Models**; while it is off it does not appear and
no chat can use it. Turning it off stops llama-server at once; chats stay and
work again when you turn it back on.

The panel also shows which engine this computer needs and its size in MB,
whether it is installed, which model is running and with which context, the last
load plan with its warnings, the **Stop now** and **Reinstall the engine**
buttons and the **Optimize for this PC** trial (see [Kira Tune](#kira-tune-the-model-split-well-between-gpu-and-ram)).

### What it downloads, from where, and where it goes

- On the first message Kira downloads, **once**, the llama.cpp build pinned for
  this Kira version (currently `b13120`) from the official `ggml-org/llama.cpp`
  releases on GitHub. The choice is automatic: **CUDA 12.4** with an NVIDIA GPU
  and a recent enough driver (Windows, about 770 MB with the CUDA libraries),
  **Vulkan** with other GPUs and with NVIDIA on Linux (about 40 MB), **processor
  only** as the last resort (about 25 MB).
- The chat shows the progress in a **KIRA LOCAL (PREVIEW)** row (MB downloaded, then
  extraction, check, start). **Stop** cancels the download without leaving
  partial files; the next message starts it again from the beginning.
- Before extracting, Kira checks the size and SHA-256 of every archive, which
  are written in Kira's code; it then extracts only regular files inside the
  engine folder, and writes at a moderate rate so that slow disks do not freeze.
- The engine goes into the Kira profile: `%LOCALAPPDATA%\Kira\data\local-engine\engine\`
  on Windows, `~/.local/share/kira/local-engine/engine/` on Linux. The
  llama-server log is `…\state\local-engine\llama-server.log` (2 MB at most,
  plus the previous one; the key never appears in it).
- **Integrity check.** At installation Kira records the SHA-256 of every
  extracted file. Before the first start of each Kira session it checks them
  again: if a file changed, was added or is missing, Kira does not start the
  engine and says so. **Reinstall the engine** deletes it, and the next message
  downloads it again.

### The models: Ollama's, never copied

- The list shows the models Ollama keeps on disk, read from its files even when
  Ollama is stopped: Kira never calls Ollama. It looks in the `OLLAMA_MODELS`
  folder if set, otherwise in `%USERPROFILE%\.ollama\models` (Windows) or
  `~/.ollama/models` (Linux). Only GGUF models that llama-server can load are
  listed.
- Kira reads only the header of the GGUF files and creates **hard links** to
  Ollama's files in `…\data\local-engine\models\<model>\`, with the file names
  llama.cpp expects for models split in several pieces. Nothing is copied: the
  model takes no extra space. That is why the model and the Kira profile must be
  on the same disk; if they are not, Kira says so and copies nothing.
- **Disk space.** A file stays on disk as long as at least one link points to
  it. If you remove a model from Ollama (`ollama rm`), its GBs **stay in use**
  as long as Kira's link exists. To free them, with Kira Local stopped, delete
  the model's folder in `local-engine\models\`: Ollama's files are never touched.
- The context is the one of the Ollama Modelfile (`num_ctx`), or 16,384 tokens
  if there is none, never above the context the model was trained for. A chat
  can change it with **Requested context** in the work panel (32K, 128K, 256K),
  as with Ollama: llama-server restarts with the new context.

### How Kira starts llama-server

- One server at a time, only on `127.0.0.1`, on a free random port, with a new
  key at every start (passed in the environment, never on the command line),
  without the web interface and with `--offline`. Kira waits until it is ready
  and checks that it refuses requests without the key.
- The options come from **Kira Tune's load plan**, computed at every start with
  the memory free at that moment (see below): layers on the GPU, experts in RAM
  (`--n-cpu-moe`), context, micro-batch (`--ubatch-size`, `--batch-size`),
  threads equal to the physical cores, `q8_0` KV cache and flash attention, a
  single slot. The `per_layer_token_embd` table, when the model has one, stays
  in RAM; the image projector, if any, is loaded with `--mmproj`.
- llama.cpp `b13120` has its own automatic adjustment, `--fit`, on by default:
  before loading the model it measures memory again and changes the values left
  unset. Kira sets them all and turns it off (`--fit off`), so what runs is
  exactly the plan Kira computed and showed.
- The same server answers the next messages as long as the model and the
  requested context stay the same; with another model or another context Kira
  restarts it. If another chat is still receiving an answer from a different
  model, Kira says so and does not interrupt it.

### Kira Tune: the model split well between GPU and RAM

Many models do not fit entirely in GPU memory (for example a 35B MoE on a
12 GB RTX 3060). Kira Tune decides how to split them before every start,
reading only the GGUF file's header:

- **It measures the PC with the server stopped.** Before starting (or
  restarting) a model, Kira stops its llama-server and then measures free VRAM,
  available RAM, physical cores and disk type. This way the memory held by the
  old server does not look used by other programs.
- **It computes the plan.** The GPU holds the KV cache, the compute buffer, the
  attention and shared parts of every layer and the output, plus the memory the
  driver itself uses (about 256 MB); the space left takes as many expert layers
  as possible, the others stay in RAM. Kira always leaves at least **1 GB of the
  GPU** free for the desktop, the browser and its own window; when it does not
  know how much GPU memory is free, it assumes 1 GB already in use. The
  multi-token prediction (MTP) head, which llama.cpp does not load, is not
  counted. If the VRAM is not enough the context steps down, to 32K at most.
  When the VRAM is tight, the **image projector stays in RAM**
  (`--no-mmproj-offload`): vision works, more slowly, and the GPU keeps a few
  more expert layers.
- **Micro-batch.** Kira uses 1024 instead of 512 when that keeps the same
  context and costs at most two expert layers in RAM: reading long texts is
  30-50% faster.
- **Warnings.** Context reduced, projector in RAM, model only partly on the GPU,
  tight RAM, chat cache reduced or off, page file to be enlarged, GPU already
  used by other programs, Kira Tune's configuration in use: they appear in the
  chat's **KIRA LOCAL (PREVIEW)** row at start and in **Settings → Connections → Kira
  Local (preview)**, with the last plan (context, GB of GPU and RAM, experts in RAM).

### Memory that grows with use

While it works, llama-server keeps two things in RAM that are empty at start and
then grow. Kira counts and limits both, and always passes the values to
llama-server:

- **The chat cache** (`--cache-ram`). When another chat arrives, the one
  llama-server is working on is copied to RAM; when it comes back, it resumes
  from there instead of being read again from the start: on a long chat that
  saves from tens of seconds to a few minutes. llama.cpp gives it up to 8 GB.
  Kira leaves it what is left of the RAM after everything else and after the
  reserve for the system, at most 8 GB, keeping in mind that llama-server copies
  a whole chat before dropping the oldest ones. If there is no room even for one
  chat of the chosen context, the cache is off: everything works, but going back
  to a long chat means reading it again. On a PC with 40 GB of RAM it stays at
  8 GB.
- **The checkpoints** (`--ctx-checkpoints`). Some models (with a recurrent
  state, such as the hybrid Qwen models, or with a sliding window) cannot step
  back in their memory: llama-server saves a copy of it at a few points of each
  request and restarts from there when the next request begins the same way, as
  in agent turns. Each checkpoint weighs as much as that state (about 64 MB for
  Qwen4 35B); Kira keeps at most 1 GB of them, that is 16 for that model, enough
  for the agent turns measured.

### Windows' commit limit

Windows keeps count of the memory programs reserve (the **commit**): it cannot
exceed the RAM plus the page file. It also counts the memory a program uses on
the graphics card: llama-server therefore reserves about as much as its VRAM
plus its RAM, even if it takes little RAM (at 64K on a 12 GB card: about 12.7 GB
reserved, 1.4 GB really in RAM). The weights read from the model files do not
count.

Kira reads the limit and how much is already reserved, and estimates how much
llama-server will reserve, cache and checkpoints included, plus a 2 GB margin
for the other programs. The chat cache shrinks first. If that is still not
enough:

- if Windows manages the page file by itself, Kira starts the model and warns:
  Windows will enlarge it;
- if Kira does not know whether the page file can grow, it starts and warns;
- if the page file has a fixed size and it is not enough, **Kira does not start
  the model**: llama-server or other programs would fail while reserving memory.
  The **KIRA LOCAL (PREVIEW)** row says how many GB are missing and suggests letting
  Windows manage the page file (or enlarging it) or closing programs.

On Linux the limit only counts with strict overcommit
(`vm.overcommit_memory = 2`), and the graphics card's memory is not part of it.

### Protection from freezes

The weights that stay in RAM are read straight from the model files (memory
mapped): Windows can drop those pages and read them again when needed, but it
never writes them to the disk. Kira therefore tells two parts apart:

- **what must stay in RAM**: the memory llama-server allocates (KV cache and
  buffers in RAM, the image projector, the engine's own memory, about 0.5 GB,
  and the chat cache and the checkpoints at their largest size) and the weights
  read at every token (experts, layers and output kept in RAM);
- **the tables read a few rows at a time**, such as the ngram table of some
  models and the input embedding, which may stay partly on the disk.

If the first part, plus a reserve for the system (the larger of 4 GB and 15% of
the RAM), exceeds the RAM available at that moment, **Kira does not start the
model**: Windows would have to move memory to the disk, and on a cheap SSD (QLC
without DRAM) the disk saturates and the whole PC freezes. If only the tables
do not fit as well, Kira starts the model and says so: the rows it needs are
read again from the disk, more slowly, with no writes and no freeze.

The **KIRA LOCAL (PREVIEW)** row and the error card (`LOCAL_PLAN_REFUSED`) say, in Italian
and English, how much RAM would be needed and how much is available, how much
VRAM the plan would use, and what you can do (for the commit limit, see
above):

- choose a smaller context in **Requested context** (Kira names the first one
  that fits, never below 32K);
- close programs to free at least the missing GB;
- use a smaller quantization of the same model, with weights under the size
  shown.

The old llama-server is stopped anyway: without that, the measurement would not
be reliable.

### Optimize for this PC (Kira Tune's trial)

The plan is an estimate. In **Settings → Connections → Kira Local (preview)**, the
**Optimize for this PC (about 2 minutes)** button really measures the last
model Kira Local started, with its context. After the first successful start of
a model, the **KIRA LOCAL (PREVIEW)** row suggests it once.

- Kira tries 3-4 configurations near the plan: the plan itself, two expert
  layers more or fewer on the GPU, another micro-batch (512 or 1024, then 256).
  Each must pass the RAM and commit checks and leave free on the GPU the same
  1 GB margin as the plan.
- For each one it starts llama-server, sends a fixed request (about 900 tokens
  to read, 128 to write), reads the speeds llama-server itself reports
  (`timings`: tokens per second read and written) and stops it. A configuration
  that runs out of memory is recorded and the trial goes on.
- The plan stays unless another configuration is really faster: more than 3%
  faster at writing, or as fast at writing (within 3%) and more than 3% faster
  at reading. Smaller differences are measurement noise. Kira remembers the
  choice for that model, that PC, that engine build and that context
  (`local-engine/tune.json` in the profile) and uses it at every start, as long
  as it passes the RAM check with the memory free at that moment.
- The panel shows the progress ("configuration 2 of 4") and at the end the
  speeds **before** (the computed plan) and **after** (Kira Tune's choice). If
  the trial would take longer than 2 minutes, Kira stops at the configurations
  already measured and says so.
- **Limits.** The trial starts only if no chat is receiving an answer from Kira
  Local; while it runs, Kira Local chats answer "Kira Tune is measuring this
  PC" (`LOCAL_TUNE_RUNNING`) and should be sent again later. **Cancel the
  trial** stops it at once, leaving no process and without changing the
  remembered configuration; **Stop now**, turning Kira Local off or closing Kira
  cancel it too. The trial's log is `…/state/local-engine/kira-tune.log`.

### How it stops

- After the minutes of **Stop llama-server after (minutes without requests)**:
  10 by default, like Ollama's keep-alive.
- At once, with **Stop now** or by turning the switch off.
- When Kira closes. The process is also bound to Kira's service (a Job Object
  on Windows, a parent-death signal on Linux): if Kira ends abruptly,
  llama-server ends with it. Once Kira is closed, no process is left.

### Chat, tools and context

They work as with the [OpenAI-compatible endpoint](#openai-compatible-endpoint):
tools are verified on first use with `kira_probe`; the chat has the context
kept and compacted by Kira, with the same **Local model compaction threshold**;
the window is the one llama-server reports in `/props` (**Context reported by
the server** in **Context and memory**), and **Compact now** starts the model if
it is stopped. The chat can save temperature, seed and requested context. Teams
are not available yet. The longest wait without data, the progress and the
maximum length of an answer are those of local models (see
[Long answers](#long-answers-wait-progress-and-cap)): llama-server streams tool
calls while the model writes them, so the status line shows the tool, the file
and the characters and the connection does not stay silent as with Ollama.

### Privacy

Models, requests and answers stay on this computer. Kira Local's only internet
access is the engine download from GitHub, once per Kira version or after
**Reinstall the engine**.

### Errors

Every Kira Local error has a stable code (`LOCAL_ENGINE_MODIFIED`,
`LOCAL_ENGINE_DOWNLOAD`, `LOCAL_MODEL_OTHER_VOLUME`, `OLLAMA_MODEL_NOT_FOUND`,
`LOCAL_PLAN_REFUSED`, `LOCAL_TUNE_RUNNING`, `LOCAL_MODEL_SILENT`,
`LOCAL_OUTPUT_CAP`…) explained in Italian and English on
the error card, next to the service message. With `LOCAL_PLAN_REFUSED` the card
shows the numbers and the alternatives. If llama-server does not start, the
message carries the last lines of its log: often the model does not fit in
memory, and a smaller context helps.

## OpenRouter with your own key

The **OpenRouter** (`openrouter`) provider connects Kira to the unified
[OpenRouter](https://openrouter.ai) API (`https://openrouter.ai/api/v1`),
letting you run more than 450 models (Anthropic Claude, OpenAI GPT and o-series, Google
Gemini, DeepSeek V4, Qwen, Meta Llama, Moonshot Kimi, Mistral, xAI Grok) with
a single API key. Kira lists up to 128 OpenRouter models, prioritizing your
favorites. Tool support depends on the model. When the live catalog reports
an empty parameter list, Kira offers chat only.

### Configuration and API key

In **Models → OpenRouter with your own key**, enter your OpenRouter API key (`sk-or-v1-...`) and
press **Save OpenRouter configuration**:
- The key is verified via `GET /api/v1/key` and saved in Kira's private local
  profile (`$XDG_CONFIG_HOME/kira/openrouter/account.json`) with `0600`
  permissions, redacted in logs and never exposed in plain text.
- Alternatively, you can export `OPENROUTER_API_KEY` in your environment: Kira
  detects it automatically without writing it to disk.
- The panel shows the key's label, total and daily usage, remaining budget (if
  configured on the key), and *Free tier* status in real time.
- In **Pinned or custom OpenRouter models**, you can list comma-separated model
  IDs (e.g. `anthropic/claude-sonnet-5.5, deepseek/deepseek-v4.1-flash, openai/gpt-5.4`)
  to always highlight at the top of the catalog.

### Dynamic catalog and context-aware model adaptation

Kira queries `GET /api/v1/models` and automatically adapts every
`POST /api/v1/chat/completions` request to the actual capabilities declared by
OpenRouter for the selected model:
- **Context window and `max_tokens`**: reads `context_length` and
  `top_provider.max_completion_tokens`, automatically sizing the portable
  history budget and completion token limit.
- **Kira native tools**: all project tools (`fs.*`, `shell.run`,
  `kira_browser__*`, `kira_computer__*`, `kira.team_*`, `kira.research_*`,
  `kira.help_*`, `kira_studio__*`, `canvas.*`) are exposed in OpenAI
  function-calling format (`tools`) and executed locally by Kira under the
  project's permissions. If a specific model or upstream endpoint rejects the
  `tools` parameter, Kira automatically retries the turn without tools rather
  than failing the conversation.
- **Vision and isolated Computer**: for every model declaring `"image"` in
  `architecture.input_modalities`, Kira enables attached image inputs and visual
  screenshots from the isolated Browser and Computer (`data:image/png;base64,...`).
- **Extended reasoning (`reasoning` / `thinking`)**: for models declaring
  `reasoning` or `include_reasoning` in `supported_parameters`, Kira exposes
  the effort levels the catalog's `reasoning` object lists for the model
  (`supported_efforts`; **off** only when reasoning is not `mandatory`, a saved
  level the model does not accept runs at the nearest one), sends the unified
  `reasoning: {"effort": ...}` parameter, and streams reasoning deltas
  (`delta.reasoning` / `delta.reasoning_details`) into the **Reasoning summary**
  panel.
- **Automatic prompt caching**: when the selected model belongs to the Anthropic
  Claude (`anthropic/*`) or Google Gemini (`google/*`) families, Kira
  automatically attaches `cache_control: {"type": "ephemeral"}` breakpoints to
  the system prompt and recent large user turns to lower latency and token cost.
- **Cost telemetry and `:free` models**: per-token input, output, and cache
  rates are populated dynamically from the OpenRouter catalog's `pricing` object
  (including `$0` `:free` models).

### Anti-stall protection and automatic fallback for `:free` models

OpenRouter's free models (`...:free` and `openrouter/free`) share public queues
on upstream providers that occasionally emit SSE keep-alive comments
(`: OPENROUTER PROCESSING`) indefinitely without producing payload tokens:
- Kira distinguishes SSE keep-alive comments from real `data:` chunks and
  enforces a dedicated first-event timeout (15 seconds) on `:free` models so
  stalled upstream queues never hang the turn indefinitely.
- When the selected model is a free model and the upstream stalls before the
  first token or returns `404`, `408`, `429`, `500`, `502`, `503` or `504`,
  Kira automatically tries a chain of other free models, starting with
  `openrouter/free`. With attached images the chain only includes the free
  models that accept them. A **NOTICE** in the chat states which free model
  took over the request.
- The change applies to that request: the chat keeps the model you selected and
  the next request starts from it again. This is one of the two exceptions to
  the rule that Kira does not change model on its own; OpenRouter's paid models
  are never replaced.

## Switching provider or model within the same chat

You can change model and reasoning level from the model chip without creating
another chat; the change applies from the next request. To change provider,
choose the provider in the chip's window: a window lets you check model,
reasoning and, for Direct OpenAI, account, before pressing **Continue in this
chat**. Kira offers the last choices saved for that provider; the first
time you must choose a model. If the saved model is no longer available, it is
not replaced with another one. You can cancel and keep the current
configuration.

**What is kept:** chat, project, title, recorded history, draft (text and
images), chat goal and all previous events. A draft with images remains, but
you will be able to send it only to a model that supports vision.

**What is not transferred:** the provider's internal state, private reasoning,
encrypted native state and provider-specific capabilities. Kira passes the new
provider a portable context within declared limits: with Codex, Ollama,
Google Cloud, Kira Cloud, DeepSeek Web, Claude Code and OpenRouter with your own key an excerpt
of the conversation and of the tool outcomes; with Direct OpenAI, OpenAI API and DeepSeek
Account the whole paginated archive in their persistent context. Project instructions, important notes and goal are supplied
separately. Previous tool calls are historical data: they are never re-run
during a switch.

**When it is possible:** only in an ordinary, non-archived chat, with work
stopped and the queue empty (a paused queue with pending requests blocks the
switch). Project reservations, native operations in progress, incomplete
cleanups and active Teams or delegations block it too. The chats of Team
members cannot be switched individually. The switch sends no prompt and starts
no model; Kira waits for the service's confirmation before enabling the new
turn. If something fails, the chat stays on the previous configuration and
remains usable.

**Returning to Codex** opens a new native thread with the portable context of
the same Kira chat. The previous Codex thread stays recorded but is not resumed
as if the intermediate turns had happened inside it. For the same reason, a
native branch at an intermediate point is possible only for the requests of the
active Codex generation; at the end of the chat the branch is always available
and portable branches copy the dialogue even across provider boundaries.

**Account change with Direct OpenAI:** the first transition to Direct OpenAI
binds the selected or active account; later transitions keep that binding even
if you changed the account for new chats. To use another account, choose Direct
OpenAI again in the chip's window and select the account. Kira verifies sign-in
and plan permission before confirming.

**Model or reasoning only:** changing model or reasoning level within the same
provider and account is a configuration change: the native reference (Codex
thread, Claude Code session) stays the same. DeepSeek Web keeps its remote chat
when only the reasoning level changes and opens a new one when the model
changes, because each remote chat is bound to its model. Reasoning is kept if
the new model supports it, otherwise it returns to the provider's default. Provider-specific options (Codex service tier, Ollama's
**Requested context**) stay with that provider and come back when you select it
again; the shared tool settings apply to all.

After a provider or account change, the **Always allow the agent’s actions in
this chat** consent returns to per-action confirmation.

## Usage and resources

The context ring in the composer, **+ → More → Usage and costs** and **Manage
usage** open the same panel.
The provider selector inside it only chooses which source you are consulting:
it does not change the chat's provider.

### What it shows for each provider

| Provider | Account data | Local measures |
| --- | --- | --- |
| Codex | Quota windows, percentages, reset, credits read from the Codex account (**Refresh**) | Tokens from the provider's last report |
| Direct OpenAI | The chat's account and the **Plan usage ↗** link; no quota exposed | Tokens recorded in the last seven days for this profile |
| OpenAI API | Key source and **OpenAI usage** | Tokens and estimated costs when the model price is known |
| Google Cloud · Vertex AI | Active account (isolated or WSL2 system), `project_id` and region (`global`) | Input/cached/output tokens and estimated API cost telemetry on Vertex AI rates |
| Kira Cloud | Account and plan, **Monthly quota** (percentage available and used, renewal date) and **Kira Eco today**, read from your Kira account (**Refresh**); with a service that still counts in credit, **Monthly plan credit** and **Extra credits** with the remaining and total amounts and the renewal date. The plan's request limits are in **Models → Kira Cloud** | Tokens recorded over the last seven days for this profile; no cost derived from list prices, because what counts is the monthly quota (or the credit) |
| Ollama | No account | Tokens, durations and context loaded from the last response; model RAM/VRAM if Ollama reports them |
| Kira Local | No account | Tokens reported by llama-server in its answers |
| DeepSeek Account | No quota exposed | Tokens reported by the responses |
| DeepSeek Web | No quota exposed | None: the site reports no token counts |
| Claude Code | 5-hour and weekly windows reported by Claude Code, extra usage | Turn and last-request tokens, model window |
| OpenRouter with your own key | API key label, total/daily usage, remaining budget and *Free tier* status from `/api/v1/key` | Input/cached/output tokens and real or estimated cost from the OpenRouter catalog's dynamic pricing |

The summary always distinguishes **last request**, **conversation totals** and
**context capacity**. The capacity is the model's window (from the catalog or
from the provider), not a measure of the tokens left; with Direct OpenAI it may
appear before the first response because it is read from the account's catalog. For Ollama the view separates the size of the installed model, the
context declared by the model, the requested context, the loaded context and
the allocated memory: the device's total memory is not inferred from the
model's allocation.

The local measures of the last seven days count distinct runs and generation
cycles; the additional compaction requests are counted separately and included
in the totals. Cached input is part of the input and is not added twice. The
view states the period, the observation date and the selected account, and
flags when coverage is incomplete. The measures exclude the activity of other
applications.

**Original data** shows the JSON of the usage and resource data as received,
without the internal compaction states. A missing value stays **Not
available**; zero appears only when the provider really reports it.

### What Kira does not invent

No prices, no savings percentage, no balance inferred from tokens, no estimated
reset time. The tokens of a request do not say how much of your plan is left;
the computer's resources do not indicate the consumption of a remote model; a
percentage or a reset date does not guarantee that the next request will be
accepted.

**Open ChatGPT**, **Plan usage ↗** and **Open claude.ai** open the system
browser with the official page; the browser may be signed in to an account
different from the one selected in Kira, so verify the account shown by the
page. On WSL, if the native browser does not start, Kira tries the Windows
default browser.

## Reasoning summary

When the provider supplies it, Kira's response shows under its header the
closed line **› Reasoning** with the title of the step or the status
(available, partial, truncated, no summary); a click opens it with the provider
and the text, which you can select. Each response carries the summary of its
own run: the text of an old run is never presented as the current one. Until
the response has started, the incoming summary appears in the **Reasoning
summary** panel above the composer, which also lets you consult the previous
runs of the same chat.

| Provider | Public summary |
| --- | --- |
| Codex | Yes |
| Direct OpenAI · ChatGPT | Yes |
| OpenAI API | Yes, when available for the model |
| Google Cloud · Vertex AI | Yes (`includeThoughts` on Gemini 3.x / 4 and `thinking` blocks on Vertex Claude) |
| Kira Cloud | Yes, with models that expose reasoning |
| Ollama | No (the raw internal reasoning stays excluded) |
| DeepSeek Account | No |
| DeepSeek Web | Yes, with DeepSeek Reasoner (web): the reasoning that the site shows |
| Claude Code · personal use | No |
| OpenRouter with your own key | Yes (`reasoning` / `reasoning_details` deltas on models with extended reasoning) |

The summary is the public text that the provider decides to share (for DeepSeek
Web, the reasoning that `chat.deepseek.com` shows on its own page); it is not
the private reasoning and does not certify that an operation was performed or a
goal reached: for that, the tool receipts and the recorded outcomes apply.
**Thinking…** keeps indicating processing; a summary is not a final answer.
Summaries do not enter the portable context, branches, history search or the
proof of a goal; in Markdown and JSON exports they appear labeled separately.

Per run, at most 64 parts and 64 KiB of text are kept; omitted parts are
flagged. In **Settings**, **Show reasoning summaries** hides or shows the panel
without interrupting the work and without changing model. If the provider does
not send a summary or does not support the feature, Kira says so and carries
on; past runs are not repeated to generate one.

## References

- OpenAI, Sign in with ChatGPT: [registration and sign-in](https://developers.openai.com/siwc/token-sharing-open-source/sign-in),
  [profiles and sessions](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions),
  [models and inference](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference),
  [preview limitations](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations),
  [errors and recovery](https://developers.openai.com/siwc/token-sharing-open-source/errors-and-recovery),
  [image inputs](https://developers.openai.com/api/docs/guides/images-vision?api-mode=responses).
- OpenAI, [Codex App Server](https://developers.openai.com/codex/app-server/).
- OpenRouter: [API Reference](https://openrouter.ai/docs/api-reference/overview), [Models API](https://openrouter.ai/docs/api-reference/models/get-models), [Tool Calling](https://openrouter.ai/docs/features/tool-calling), [Reasoning Tokens](https://openrouter.ai/docs/use-cases/reasoning-tokens), [Prompt Caching](https://openrouter.ai/docs/features/prompt-caching).
- Ollama: [chat](https://docs.ollama.com/api/chat), [tool calling](https://docs.ollama.com/capabilities/tool-calling), [loaded models](https://docs.ollama.com/api/ps).
- DeepSeek Harness: [account sign-in](https://github.com/deepseek-ai/deepseek-harness/tree/master/packages/credentials/deepseek-account-platform), [account Messages provider](https://github.com/deepseek-ai/deepseek-harness/tree/master/packages/llm/llm-deepseek-account), [discussion on the managed key after logout](https://github.com/deepseek-ai/deepseek-harness/discussions/9472).
- [Playwright](https://playwright.dev/python/), the engine of Kira's isolated browser.

Related documents: [User guide](USER_GUIDE.md),
[Browser and Computer](BROWSER_AND_COMPUTER.md),
[Context and memory](CONTEXT_AND_MEMORY.md),
[Permissions and security](PERMISSIONS_AND_SECURITY.md), [Teams](TEAMS.md),
[Autonomous goals](AUTONOMOUS_GOALS.md), [Research](RESEARCH.md),
[Installation](INSTALLATION.md).

