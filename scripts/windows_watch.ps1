#requires -Version 5.1
<#
Windows-side, one-shot availability check. Copy to a Windows local drive before
scheduling: reading this script/config/state through a WSL share would start WSL.
Dot sourcing only defines functions. No task installation or Docker operations.
UTF-8 BOM is required for Japanese text in Windows PowerShell 5.1.
#>
[CmdletBinding()]
param([string]$ConfigPath)

Set-StrictMode -Version Latest
$script:WatchAlertName = '【要対応】型枠CADのWindows見張り.txt'

function Read-WatchConfig([string]$Path) {
    # Reject a WSL share before any file access, even when auto-start is disabled.
    if ($Path -notmatch '^[A-Za-z]:[\\/]') {
        throw '設定ファイルは Windows のローカルドライブの絶対パスで指定してください。'
    }
    try {
        $json = [IO.File]::ReadAllText($Path)
        $raw = $json | ConvertFrom-Json -ErrorAction Stop
    }
    catch { throw '設定ファイルを読めません。Windows 側の JSON ファイルを確認してください。' }
    $config = @{
        AutoStartWsl = $false
        FailureThreshold = 2
        TimeoutSeconds = 10
    }
    $allowed = @('PublicUrl', 'Distribution', 'AlertDirectory', 'StateDirectory') + @($config.Keys)
    # PowerShell 5.1 unwraps a one-element JSON array on the pipeline.
    if (!$json.TrimStart().StartsWith('{') -or $null -eq $raw -or $raw -isnot [pscustomobject]) {
        throw '設定は JSON のオブジェクトにしてください。'
    }
    foreach ($property in $raw.PSObject.Properties) {
        if ($property.Name -cnotin $allowed) { throw '設定に未対応の項目があります。設定例の名前を確認してください。' }
        $config[$property.Name] = $property.Value
    }
    foreach ($name in @('PublicUrl', 'Distribution', 'AlertDirectory', 'StateDirectory')) {
        if ($config[$name] -isnot [string] -or [string]::IsNullOrWhiteSpace($config[$name])) {
            throw "設定 $name が必要です。"
        }
    }
    if ($config.AutoStartWsl -isnot [bool]) { throw 'AutoStartWsl は true / false にしてください。' }
    foreach ($item in @(@('FailureThreshold', 1, 12), @('TimeoutSeconds', 1, 30))) {
        $value = $config[$item[0]]
        if (($value -isnot [int] -and $value -isnot [long]) -or $value -lt $item[1] -or $value -gt $item[2]) {
            throw "設定 $($item[0]) の整数が範囲外です。"
        }
    }
    if ($config.Distribution -cnotmatch '^[\p{L}\p{Nd}][\p{L}\p{Nd} ._-]{0,63}$' -or $config.Distribution -ne $config.Distribution.Trim()) {
        throw 'Distribution には対象の WSL の登録名を指定してください。'
    }
    $uri = $null
    if (![uri]::TryCreate($config.PublicUrl, [UriKind]::Absolute, [ref]$uri) -or
        ($uri.Scheme -ne 'https' -and !($uri.Scheme -eq 'http' -and $uri.Host -eq '127.0.0.1')) -or
        $uri.UserInfo -or $uri.Query -or $uri.Fragment -or $uri.AbsolutePath -ne '/') {
        throw 'PublicUrl は HTTPS の配信元だけを指定してください。試験は http://127.0.0.1:ポート を使えます。'
    }
    $config.PublicUrl = $uri.GetLeftPart([UriPartial]::Authority)
    foreach ($name in @('AlertDirectory', 'StateDirectory')) {
        # Do not resolve or access a UNC/WSL path, even for validation.
        if ($config[$name] -notmatch '^[A-Za-z]:[\\/]') { throw "設定 $name は Windows のローカルドライブの絶対パスにしてください。" }
        $config[$name] = [IO.Path]::GetFullPath($config[$name])
    }
    if (![IO.Directory]::Exists($config.AlertDirectory)) { throw '通知先のフォルダがありません。設定の AlertDirectory を確認してください。' }
    return $config
}

function Invoke-WatchProcess {
    param(
        [string]$FilePath,
        [string[]]$Arguments,
        [int]$TimeoutSeconds = 10,
        [bool]$UnicodeOutput = $true
    )
    $process = New-Object Diagnostics.Process
    $process.StartInfo.FileName = $FilePath
    # Callers use fixed switches and a validated distribution name; never a shell.
    # WSL treats quoted switches as a Linux command on some versions. Quote only
    # values that need it (e.g. a distribution name containing spaces).
    $process.StartInfo.Arguments = ($Arguments | ForEach-Object {
        if ($_ -eq '' -or $_ -match '[\s"]') { '"' + $_.Replace('"', '\"') + '"' }
        else { $_ }
    }) -join ' '
    $process.StartInfo.UseShellExecute = $false
    $process.StartInfo.CreateNoWindow = $true
    $process.StartInfo.RedirectStandardOutput = $true
    $process.StartInfo.RedirectStandardError = $true
    if ($UnicodeOutput) { $process.StartInfo.StandardOutputEncoding = [Text.Encoding]::Unicode }
    try {
        $null = $process.Start()
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        if (!$process.WaitForExit($TimeoutSeconds * 1000)) {
            # Kill only this client, never the distribution or Docker.
            try { $process.Kill() } catch { }
            $null = $process.WaitForExit(1000)
            return @{ ExitCode = -1; TimedOut = $true; Output = '' }
        }
        if (!$stdout.Wait(1000) -or !$stderr.Wait(1000)) {
            return @{ ExitCode = -1; TimedOut = $true; Output = '' }
        }
        return @{ ExitCode = $process.ExitCode; TimedOut = $false; Output = $stdout.Result }
    } catch {
        return @{ ExitCode = -1; TimedOut = $false; Output = '' }
    } finally { $process.Dispose() }
}

function ConvertFrom-WatchWslList([string]$Output) {
    ($Output.Replace([string][char]0, '') -split '[\r\n]+') |
        ForEach-Object { $_.Trim().TrimStart([char]0xFEFF) } | Where-Object { $_ }
}

function Get-WatchWslState {
    param([string]$Distribution, [scriptblock]$Runner = {
        param($Arguments, $TimeoutSeconds)
        Invoke-WatchProcess -FilePath (Join-Path $env:WINDIR 'System32/wsl.exe') -Arguments $Arguments -TimeoutSeconds $TimeoutSeconds
    })
    # Listing does not launch a distribution. A typo/error must not trigger recovery.
    $installed = & $Runner @('--list', '--quiet') 10
    if ($installed.ExitCode -ne 0 -or $installed.TimedOut) { return 'unknown' }
    if ($Distribution -notin @(ConvertFrom-WatchWslList $installed.Output)) { return 'unknown' }
    $running = & $Runner @('--list', '--running', '--quiet') 10
    if ($running.ExitCode -ne 0 -or $running.TimedOut) { return 'unknown' }
    if ($Distribution -in @(ConvertFrom-WatchWslList $running.Output)) { return 'running' }
    return 'stopped'
}

function Start-WatchWsl {
    param([string]$Distribution, [scriptblock]$Runner = {
        param($Arguments, $TimeoutSeconds)
        Invoke-WatchProcess -FilePath (Join-Path $env:WINDIR 'System32/wsl.exe') -Arguments $Arguments -TimeoutSeconds $TimeoutSeconds
    })
    $result = & $Runner @('--distribution', $Distribution, '--exec', '/bin/true') 30
    return ($result.ExitCode -eq 0 -and !$result.TimedOut)
}

function Get-WatchHttpState($Config) {
    Add-Type -AssemblyName System.Net.Http
    $handler = New-Object Net.Http.HttpClientHandler
    $handler.AllowAutoRedirect = $false
    # Synthetic loopback tests must never use a configured external proxy.
    if (([uri]$Config.PublicUrl).Host -eq '127.0.0.1') { $handler.UseProxy = $false }
    $client = New-Object Net.Http.HttpClient($handler)
    $client.Timeout = [timespan]::FromSeconds($Config.TimeoutSeconds)
    $client.MaxResponseContentBufferSize = 2097152
    $client.DefaultRequestHeaders.Add('ngrok-skip-browser-warning', '1')
    $client.DefaultRequestHeaders.Add('Cache-Control', 'no-cache')
    $state = @{ FrontStatus = 0; HealthStatus = 0; HealthBodyOk = $false }
    try {
        foreach ($path in @('/', '/api/health')) {
            $response = $null
            try {
                $response = $client.GetAsync($Config.PublicUrl + $path).GetAwaiter().GetResult()
                if ($path -eq '/') { $state.FrontStatus = [int]$response.StatusCode }
                else {
                    $state.HealthStatus = [int]$response.StatusCode
                    if ($state.HealthStatus -eq 200) {
                        $json = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult()
                        $body = $json | ConvertFrom-Json -ErrorAction Stop
                        $state.HealthBodyOk = ($json.TrimStart().StartsWith('{') -and
                            $body -is [pscustomobject] -and $body.status -is [string] -and $body.db -is [string] -and
                            $body.status -ceq 'healthy' -and $body.db -ceq 'connected')
                    }
                }
            } catch {
                # Never print exception text containing the configured public URL.
            } finally { if ($null -ne $response) { $response.Dispose() } }
        }
    } finally { $client.Dispose(); $handler.Dispose() }
    return $state
}

function Write-WatchFile([string]$Path, [string]$Text) {
    $temp = $Path + '.' + [guid]::NewGuid().ToString('N') + '.tmp'
    try {
        [IO.File]::WriteAllText($temp, $Text, (New-Object Text.UTF8Encoding($true)))
        # In Windows PowerShell 5.1, $null binds to an empty string here, which
        # .NET rejects as a backup path. NullString passes an actual null.
        if ([IO.File]::Exists($Path)) { [IO.File]::Replace($temp, $Path, [NullString]::Value) }
        else { [IO.File]::Move($temp, $Path) }
    } finally { if ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) } }
}

function Invoke-WatchCycle {
    param(
        $Config,
        [scriptblock]$WslProbe = { param($c) Get-WatchWslState $c.Distribution },
        [scriptblock]$HttpProbe = { param($c) Get-WatchHttpState $c },
        [scriptblock]$WakeAction = { param($c) Start-WatchWsl $c.Distribution }
    )
    [IO.Directory]::CreateDirectory($Config.StateDirectory) | Out-Null
    $lock = [IO.File]::Open((Join-Path $Config.StateDirectory 'watch.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    try {
        $statePath = Join-Path $Config.StateDirectory 'state.json'
        $alertPath = Join-Path $Config.AlertDirectory $script:WatchAlertName
        $sha = [Security.Cryptography.SHA256]::Create()
        try { $target = [Convert]::ToBase64String($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($Config.PublicUrl + '|' + $Config.Distribution))) }
        finally { $sha.Dispose() }
        $state = [pscustomobject]@{
            Version = 1; Target = $target; Failures = 0; Notified = @()
            WakeAttempted = $false; WakeResult = 'disabled'; CheckedAt = ''
        }
        if ([IO.File]::Exists($statePath)) {
            try {
                $saved = [IO.File]::ReadAllText($statePath) | ConvertFrom-Json -ErrorAction Stop
                if ($saved.Version -ne 1 -or $saved.Target -isnot [string] -or
                    ($saved.Failures -isnot [int] -and $saved.Failures -isnot [long]) -or $saved.Failures -lt 0 -or
                    $saved.WakeAttempted -isnot [bool] -or $saved.Notified -isnot [array] -or
                    $saved.WakeResult -notin @('disabled', 'not-needed', 'pending', 'requested', 'failed') -or
                    $saved.CheckedAt -isnot [string]) { throw 'Invalid state' }
                if ($saved.Target -ceq $target) { $state = $saved }
            } catch { throw '状態ファイルを読めません。知らせを残して停止します。state.json を確認してください。' }
        }
        $wsl = & $WslProbe $Config
        $http = & $HttpProbe $Config
        if ($wsl -notin @('running', 'stopped', 'unknown')) { throw 'WSL の判定が不明です。' }
        $faults = @()
        if ($wsl -ne 'running') { $faults += 'wsl-' + $wsl }
        if ($http.FrontStatus -ne 200) { $faults += 'screen-unavailable' }
        if ($http.HealthStatus -ne 200 -or !$http.HealthBodyOk) { $faults += 'api-unavailable' }
        $signature = $faults -join ','
        $healthy = ($faults.Count -eq 0)
        $action = 'none'
        $wake = $false
        $state.CheckedAt = [datetime]::UtcNow.ToString('o')
        if ($healthy) {
            $state.Failures = 0
            $state.Notified = @()
            $state.WakeAttempted = $false
            $state.WakeResult = 'not-needed'
            if ([IO.File]::Exists($alertPath)) { [IO.File]::Delete($alertPath); $action = 'clear' }
        } else {
            $state.Failures = [Math]::Min($state.Failures + 1, 12)
            if ($state.Failures -ge $Config.FailureThreshold) {
                if ($Config.AutoStartWsl -and $wsl -eq 'stopped' -and !$state.WakeAttempted) {
                    $wake = $true
                    $state.WakeAttempted = $true
                    $state.WakeResult = 'pending'
                }
                if ($signature -notin $state.Notified) {
                    $wslText = @{ running = '動作中'; stopped = '停止中'; unknown = '確認できません（登録名・Windows 側の WSL を確認）' }[$wsl]
                    $recoveryText = if ($Config.AutoStartWsl) { '有効。停止中と確かめられた時だけ、一連の不調につき WSL の起動を1回試します。起動後の復旧は次回確認します。' } else { '無効。自動では起動しません。' }
                    $message = @"
型枠積算CAD の Windows 側の見張りが不調を検知しました。

WSL（$($Config.Distribution)）: $wslText
画面: HTTP $($http.FrontStatus) ／ /api/health: HTTP $($http.HealthStatus)
処理の入口とデータベースの正常応答: $($http.HealthBodyOk)
HTTP 0 は接続失敗・時間切れ等です。ネットワーク障害とサービス停止はこの確認だけでは区別できません。
連続する不調: $($state.Failures) 回
WSL の自動起動: $recoveryText

対応: 開発担当にこのファイルを見せ、停止の予定と Windows のネット接続を確認してください。
自動起動はコンテナを作り直しません。意図して止めたコンテナは担当者が確認してください。
同じ止まり方では書き直しません。正常に戻ると、このファイルだけを片付けます。
検知日時: $([datetime]::Now.ToString('yyyy-MM-dd HH:mm:ss zzz'))
"@
                    Write-WatchFile $alertPath $message
                    $state.Notified = @($state.Notified) + @($signature)
                    $action = 'notify'
                }
            }
        }
        # Persist before requesting a wake so a crash cannot cause repeated starts.
        Write-WatchFile $statePath ($state | ConvertTo-Json -Depth 4)
        if ($wake) {
            try { $ok = & $WakeAction $Config } catch { $ok = $false }
            $state.WakeResult = if ($ok -eq $true) { 'requested' } else { 'failed' }
            Write-WatchFile $statePath ($state | ConvertTo-Json -Depth 4)
        }
        return [pscustomobject]@{
            Healthy = $healthy; WslState = $wsl; FrontStatus = $http.FrontStatus
            HealthStatus = $http.HealthStatus; HealthBodyOk = $http.HealthBodyOk
            AlertAction = $action; Failures = $state.Failures; WakeResult = $state.WakeResult
        }
    } finally { $lock.Dispose() }
}

if ($MyInvocation.InvocationName -ne '.') {
    $ErrorActionPreference = 'Stop'
    try {
        if (!$ConfigPath) { throw '設定ファイルが必要です。' }
        $config = Read-WatchConfig $ConfigPath
        $result = Invoke-WatchCycle $config
        $result | ConvertTo-Json -Compress
        if ($result.Healthy) { exit 0 }
        exit 1
    } catch {
        # Configuration can contain a private URL. Do not echo exception details.
        [Console]::Error.WriteLine('見張りを実行できません。設定・状態ファイル・通知先・重複実行を確認してください。')
        exit 2
    }
}
