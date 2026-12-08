# Cloudflare Telegram + local EL_AGENT bridge runbook

## Architecture and availability guarantee

The Cloudflare Worker remains the Telegram webhook front door and keeps serving the native EL_AI assistant. This integration does **not** switch the Worker to local polling, replace the Telegram webhook, change the bot token, or move existing native /task, /tasks, or /memory commands to the Hub.

Only explicitly allowlisted owner commands and owner-private file attachments are encrypted into the existing D1 queue. The Windows EL_AI consumer polls the signed /bridge/pull endpoint over outbound HTTPS and completes a job through the signed bridge endpoints. For audio/voice uploads it downloads the file, applies the spatial stereo effect locally, and returns a WAV document. The audio-only consumer does not require EL_AGENT or Hub; those remain optional adapters.

If Windows, EL_AGENT, the local consumer, or HUB is offline:
- Telegram webhook intake and the native cloud assistant remain on Cloudflare.
- A delegated command is not executed remotely. It stays queued for a later consumer attempt.
- The owner can inspect aggregate queue counts with /queue; this command does not claim that Windows is online.
- Rebooting or restarting the local consumer does not require re-registering the Telegram webhook.

The bridge has a bounded lease/attempt policy. Jobs that cannot be safely completed are quarantined instead of being executed repeatedly without limit.

## Current command boundary

| Telegram command | Destination | Permission |
|---|---|---|
| /start, /help, /status, /task, /tasks, /memory, /memories, reminders | Cloudflare native EL_AI | Private owner chat |
| /queue | Cloudflare D1 aggregate counters | Private owner chat |
| /winstatus | EL_AGENT GET /v1/device | Private owner chat; read-only |
| /wintasks [1..15] | EL_AGENT GET /v1/tasks | Private owner chat; read-only |
| Audio/voice upload | local EL_AI spatial-audio processor -> signed WAV delivery | Private owner chat; 20 MB, 90 seconds |
| /pair CODE, /hub, /tools, /models, task-plan, memory and video metadata commands | EL_AI consumer -> optional HUB | Private owner chat; only when Hub integration is enabled |
| /devices | EL_AI -> scoped HUB device registry | Requires Telegram scope `devices:read` and separate owner grant `device.registry.read` |
| /deviceopen DEVICE_UUID APP | EL_AI -> HUB policy + device task queue -> EL_AGENT | Requires `devices:run`, owner grants `device.registry.read` + `device.app_launch`, and device scope `app.launch`; supports only fixed aliases |
| /devicestatus DEVICE_UUID TASK_UUID | EL_AI -> HUB owner-scoped task metadata | Requires `devices:read` and `device.registry.read`; status is not independent outcome verification |

The Windows bridge currently has no remote screenshot, file access, shell/Python execution, process termination, webcam/microphone capture, keystroke logging, or unrestricted mouse/keyboard control. It does not expose EL_AGENT's mutation endpoints.

## Audio-only bridge profile

This is the minimal profile for sending a song or voice message and receiving a spatial stereo WAV. It does **not** require EL_AGENT, a Hub connection, a Windows Agent token, or a local Telegram Bot API token.

In the EL_AI repository, open PowerShell and run:

~~~powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev,keyring,audio]"
Copy-Item .env.example .env
~~~

For an existing EL_AI virtual environment, installing the audio extra is sufficient:

~~~powershell
.\.venv\Scripts\python.exe -m pip install -e ".[audio]"
~~~

Set these values in the local, untracked `.env` file:

~~~dotenv
TELEGRAM_TRANSPORT=cloudflare_bridge
TELEGRAM_BRIDGE_URL=https://mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev
TELEGRAM_BRIDGE_SHARED_SECRET=THE_EXISTING_CLOUDFLARE_BRIDGE_SECRET
TELEGRAM_OWNER_IDS=THE_CONFIGURED_NUMERIC_OWNER_ID
LOCAL_AGENT_CONTROL_ENABLED=false
HUB_INTEGRATION_ENABLED=false
HUB_ALLOW_REMOTE=false
~~~

Copy the existing bridge secret from the trusted secret manager directly into the local `.env`; do not post it in chat, terminal transcripts, GitHub, or logs. The owner ID must match the allowlist already configured in Cloudflare. Do not add a Telegram bot token: the Worker owns Telegram ingress and delivery.

Start the consumer from the EL_AI repository folder:

~~~powershell
.\.venv\Scripts\python.exe -m el_ai doctor
.\.venv\Scripts\el-ai.exe
~~~

Keep this process running while using the audio feature. To run it automatically at sign-in, the Task Scheduler installer below also supports this audio-only profile and does not start or require EL_AGENT when `LOCAL_AGENT_CONTROL_ENABLED=false`.

## One-time Windows setup

Run these steps in the owner’s signed-in Windows account. Do not send API tokens or bridge secrets through Telegram or this repository.

### 1. Optional: enable the Windows Agent adapter

Skip this section for audio-only use. It is needed only for the separate read-only `/winstatus` and `/wintasks` commands.

In the EL_AGENT repository:
1. Install the project using its Windows quick-start instructions and Python 3.11+.
2. Run el-agent setup once if the local API token has not already been created. Keep the token private.
3. Run el-agent serve and check http://127.0.0.1:8765/health.
4. To start it automatically at sign-in, run the existing install-startup.ps1 from the EL_AGENT repository. It registers a user-session task at the Limited privilege level; it does not expose a network listener.

### 2. Install EL_AI and configure the local environment

In the EL_AI repository, in PowerShell:

~~~powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev,keyring,audio]"
Copy-Item .env.example .env
~~~

Edit the local .env file. Do not commit it. Set:

~~~dotenv
TELEGRAM_TRANSPORT=cloudflare_bridge
TELEGRAM_BRIDGE_URL=https://YOUR-CLOUDFLARE-WORKER-HOST
TELEGRAM_BRIDGE_SHARED_SECRET=THE-SAME-VALUE-AS-CLOUDFLARE-BRIDGE_SHARED_SECRET
TELEGRAM_OWNER_IDS=THE-SAME-NUMERIC-ID-AS-CLOUDFLARE-ALLOWED_TELEGRAM_USER_ID
LOCAL_AGENT_CONTROL_ENABLED=true
EL_AGENT_API_BASE_URL=http://127.0.0.1:8765
HUB_INTEGRATION_ENABLED=false
HUB_ALLOW_REMOTE=false
~~~

Use the Worker's public HTTPS origin as TELEGRAM_BRIDGE_URL; do not append /telegram/webhook. The client calls /bridge/pull and /bridge/complete relative to this origin. The bridge shared secret must match the existing Cloudflare BRIDGE_SHARED_SECRET binding exactly. Copy it locally from the secret manager without displaying it in a terminal transcript. TELEGRAM_OWNER_IDS must match the numeric owner ID already configured in Cloudflare. Do not paste either value into ChatGPT, GitHub issues, or logs.

The EL_AI and EL_AGENT APIs must run as the same Windows user so their OS credential vaults are available. No inbound firewall rule or public tunnel is needed.

### 3. Store the Agent token in Windows Credential Manager

The token printed by the existing EL_AGENT setup process is entered directly into the hidden-input EL_AI command. It is not written into .env, the repository, command-line arguments, or logs:

~~~powershell
.\.venv\Scripts\el-ai.exe agent-token set
.\.venv\Scripts\el-ai.exe agent-token status
~~~

The set command prompts twice without echoing input and verifies the stored value. It never prints the token. To remove it later:

~~~powershell
.\.venv\Scripts\el-ai.exe agent-token delete
~~~

### 4. Validate and register restart-on-failure startup

Start the local Agent first, then run:

~~~powershell
.\.venv\Scripts\python.exe -m el_ai doctor
.\scripts\windows\install-el-ai-bridge-startup.ps1
~~~

The installer validates the local configuration without printing secret values. When `LOCAL_AGENT_CONTROL_ENABLED=true`, it additionally verifies the loopback Agent health endpoint and OS-vault token; when false, those Agent checks are skipped. It registers a per-user Task Scheduler job and starts the consumer. The task runs without administrator elevation and restarts the consumer after a non-zero exit, with a one-minute retry interval. It starts after the owner signs in; it is not an always-on service before Windows login.

To inspect the task:

~~~powershell
Get-ScheduledTask -TaskName "MR_SIAVASH_EL_AI_Bridge"
Get-ScheduledTaskInfo -TaskName "MR_SIAVASH_EL_AI_Bridge"
~~~

Consumer stdout/stderr is captured under %LOCALAPPDATA%\MR_SIAVASH_EL_AI\logs. The runner removes logs older than 14 days.

## Telegram acceptance

Send these commands in the private chat with the configured owner account:

1. /start — confirms the native Cloudflare bot still responds.
2. /queue — shows aggregate pending/active/quarantined counts only.
3. /winstatus — should return the local Windows Agent contract through the encrypted queue.
4. /wintasks — should show scheduled tasks, or a clear empty-state response.

The local consumer should record a successful pull/completion in its aggregate worker metrics. Do not treat an acknowledgement that a job entered the queue as proof that Windows completed it.

## Optional HUB activation and pairing

HUB remains independent and opt-in. Its absence must not stop the Cloudflare bot or the EL_AGENT-only consumer.

### 1. Start HUB locally

In the HUB repository, open PowerShell and run:

~~~powershell
.\\scripts\\start-local.ps1
~~~

Wait for its local readiness check to pass, then open the owner UI at http://127.0.0.1:8000/ui/ on the same PC. Initialize the owner account once if this is a fresh setup, then sign in. Keep HUB bound to 127.0.0.1. Do not expose port 8000, create a tunnel, or enable remote hosting.

### 2. Enable the optional Hub adapter in EL_AI

In the EL_AI local .env file set:

~~~dotenv
HUB_API_BASE_URL=http://127.0.0.1:8000
HUB_INTEGRATION_ENABLED=true
HUB_ALLOW_REMOTE=false
~~~

Restart the EL_AI bridge consumer. HUB remains a separate optional adapter; if it is unavailable, read-only local Agent commands continue to work and Telegram still runs on Cloudflare.

### 3. Create an owner-approved pairing challenge

In the EL_AI repository root, run:

~~~powershell
.\\.venv\\Scripts\\el-ai.exe client-id
~~~

This prints the stable EL_AI installation UUID. It is an identifier, not a credential. Obtain the numeric Telegram owner ID from the local TELEGRAM_OWNER_IDS setting; use the same ID already configured in Cloudflare ALLOWED_TELEGRAM_USER_ID. Never send either value to ChatGPT or a public issue.

In the authenticated HUB UI, open the **اتصال امن ربات تلگرام** panel. Enter the numeric Telegram owner ID, the EL_AI client UUID, and a recognizable connection label. Start with only the capabilities actually needed:

- status:read for Hub status.
- tools:read only when the bot should inspect the non-secret tools catalogue.
- tasks:read, tasks:result, and tasks:create for reading task state/results and submitting bounded tasks through the Hub Policy Engine.
- memory:search only when private Hub memory search is required.
- devices:read only when the bot should list paired device metadata.
- devices:run only when the bot should queue an allow-listed app.launch request. This does not grant device authority by itself.

Grant additional permissions separately only when a corresponding workflow is intentionally enabled. In particular, tasks:cancel and tasks:manage allow additional mutations; memory:write only approves a specifically selected active memory entry and does not permit arbitrary edits/deletion; video:read, video:analyze, video:render, and video:cancel should remain disabled until video workflows are separately reviewed. High-risk Hub tasks still require the Hub's own approval process.

### Telegram-to-device authorization

The bot pairing and device pairing are two separate identities. After pairing the bot, open the authenticated HUB UI and find **دسترسی Agent به دستگاه‌ها**. Start with `device.registry.read` only. Grant `device.app_launch` only when you are ready to test the fixed app-launch flow. Both grants expire; the HUB UI shows their expiry and supports revocation.

The Telegram client must separately receive `devices:read` and/or `devices:run` in the paired-client scope editor. These Telegram scopes never add scopes to a paired Windows or Android device.

### Pair Windows or Android as a separate HUB device

The device must be paired directly with HUB before Telegram can target it. In the EL_AGENT repository, run its documented `device-id` command to get that installation's stable ID. Create a challenge against the local HUB from the owner's authenticated session. Keep the owner token in the PowerShell process environment; do not put it in a file, command history, repository, or chat transcript:

~~~powershell
# Run in the EL_AGENT repository; copy only the device UUID from this output.
.\\.venv\\Scripts\\el-agent.exe device-id

# Enter the owner's bearer token through hidden input; it is not echoed or saved to the repo.
$secureToken = Read-Host "HUB owner token" -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureToken)
try {
  $env:MRHUB_OWNER_TOKEN = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
} finally {
  [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
}

$HubUrl = "http://127.0.0.1:8000"
$DeviceId = "PASTE_DEVICE_UUID_FROM_EL_AGENT_DEVICE_ID"
$Payload = @{
  device_id = $DeviceId
  platform = "windows"
  label = "Windows personal assistant"
  advertised_capabilities = @("device.heartbeat", "app.launch")
  scopes = @("device.heartbeat", "app.launch")
} | ConvertTo-Json
$Challenge = Invoke-RestMethod -Uri "$HubUrl/devices/pairing-challenges" -Method Post -Headers @{ Authorization = "Bearer $env:MRHUB_OWNER_TOKEN" } -ContentType "application/json" -Body $Payload
Write-Host "One-time device pairing code: $($Challenge.pairing_code)"

# In the same local Windows account, run this and enter the one-time code at the hidden prompt.
.\\.venv\\Scripts\\el-agent.exe pair --hub-url $HubUrl
.\\.venv\\Scripts\\el-agent.exe hub-status

Remove-Item Env:MRHUB_OWNER_TOKEN
Remove-Variable secureToken, ptr, Challenge, Payload
~~~

Use the returned one-time code only with the matching EL_AGENT installation's `pair` command. The sample intentionally omits `screen.capture`; add that capability and scope only after a separate review because each screenshot task requires explicit owner confirmation. Android pairing is performed in the Android companion's own pairing flow; its execution remains foreground-only and requires a separate on-device approval tap.

A device paired previously with only `device.heartbeat` cannot receive app-launch tasks. Device scopes are fixed at pairing time in the current API. Do not silently widen an existing device. Follow the EL_AGENT/HUB revocation and re-pair procedure to change its device identity and scopes.

Create the one-time pairing code in that panel. It is bound to the exact Telegram numeric ID and EL_AI client UUID, expires after five minutes, and can be used once. Transfer it only to the owner's private Telegram conversation with the bot and send:

~~~text
/pair CODE
~~~

The local EL_AI consumer exchanges the code with HUB and stores the short-lived access credential and refresh credential in the Windows Credential Manager. Do not paste the pairing code, access token, refresh token, or Hub owner password into ChatGPT, a public channel, or GitHub.

Confirm the new Telegram client appears in the HUB UI's paired-client list with only the selected scopes. The owner can change scopes or revoke that client there. If a device is lost or replaced, revoke it before pairing a replacement.

In the HUB UI's **دسترسی Agent به دستگاه‌ها** panel, grant `device.registry.read` and then `device.app_launch` only when ready. Refresh the device registry and verify the target device is active and includes `app.launch`. In EL_AI's Telegram private chat, run `/devices`, then use `/deviceopen DEVICE_UUID calculator` for a controlled first test. The bot reports queue admission, not execution; inspect the returned task ID with `/devicestatus DEVICE_UUID TASK_UUID` and confirm the device-side result. Never interpret `queued` or `claimed` as “opened successfully”.

Do not turn on remote HUB URLs, Render private networking, or broad scopes as part of the initial pairing.

## Recovery and disconnect

- **Telegram is still replying but Windows commands wait:** send /queue; confirm that the local Agent health endpoint responds; inspect the bridge scheduled task and its last-run result.
- **Consumer stopped:** Start-ScheduledTask -TaskName "MR_SIAVASH_EL_AI_Bridge". Task Scheduler retries non-zero exits automatically.
- **Agent stopped:** start the existing MR_SIAVASH_EL_AGENT user task, or run el-agent serve from its repository.
- **A queued job is quarantined:** inspect aggregate queue counts first. Do not reset the bot, delete D1 rows, or replay unknown outcomes manually.
- **Disable only the local bridge:** set LOCAL_AGENT_CONTROL_ENABLED=false, keep the Cloudflare Worker unchanged, then restart the local consumer.
- **Remove the consumer startup task:** run scripts/windows/uninstall-el-ai-bridge-startup.ps1. This does not unregister or change the Telegram webhook.
- **Roll back a Worker release:** redeploy the last known-good Worker version through Cloudflare version history while preserving the exact existing bindings and all active traffic weights. Never delete the D1 databases or alter the webhook secret as a rollback shortcut.

A restart of EL_AGENT or the local consumer is independent of the Telegram Worker. A Worker release is a separate change and must pass Worker tests and a post-deploy health check before being treated as complete.
