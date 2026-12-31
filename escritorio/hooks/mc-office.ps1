param(
    [string]$Event = ""
)

$ErrorActionPreference = "Continue"
$raw = ""
try {
    $raw = [Console]::In.ReadToEnd()
} catch {
    $raw = ""
}

$payload = $null
if ($raw) {
    try { $payload = $raw | ConvertFrom-Json } catch { $payload = $null }
}

function Get-Prop($obj, [string[]]$names) {
    if ($null -eq $obj) { return "" }
    foreach ($name in $names) {
        $value = $obj.$name
        if ($null -ne $value -and "$value" -ne "") { return "$value" }
    }
    return ""
}

$sessionId = Get-Prop $payload @("session_id", "conversation_id", "conversationId", "sessionId")
$prompt = Get-Prop $payload @("prompt")
$status = Get-Prop $payload @("status")
$eventName = $Event
if (-not $eventName) {
    $eventName = Get-Prop $payload @("hook_event_name", "event", "hookEventName")
}

$office = Join-Path $env:USERPROFILE ".cursor\mc-office"
New-Item -ItemType Directory -Force -Path $office | Out-Null
$line = @{
    at_ms = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
    event = $eventName
    session_id = $sessionId
    conversation_id = $sessionId
    prompt = if ($prompt.Length -gt 240) { $prompt.Substring(0, 240) } else { $prompt }
    status = $status
} | ConvertTo-Json -Compress
$eventsFile = Join-Path $office "events.jsonl"
$utf8 = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::AppendAllText($eventsFile, $line + [Environment]::NewLine, $utf8)

switch ($eventName) {
    "beforeSubmitPrompt" { Write-Output '{"continue":true}' }
    "preToolUse" { Write-Output '{"permission":"allow"}' }
    default { Write-Output '{}' }
}
