# Windows PowerShell 5.1 / no Pester, installation, real alerts, or recovery actions.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot '../windows_watch.ps1')

$script:Passed = 0
$script:Failed = 0
$script:FixtureNumber = 0
$script:WakeCalls = 0
# Run a copy from a dedicated Windows-local temporary directory. Keep every
# fixture below that copy, including child PowerShell temporary/cache files.
$testRoot = Join-Path $PSScriptRoot ('formwork-watch-test-' + [guid]::NewGuid())
[IO.Directory]::CreateDirectory($testRoot) | Out-Null
$previousTemp = $env:TEMP
$previousTmp = $env:TMP
$previousCache = $env:PSModuleAnalysisCachePath
$env:TEMP = $testRoot
$env:TMP = $testRoot
$env:PSModuleAnalysisCachePath = Join-Path $testRoot 'module-analysis-cache'

function Assert-Equal($Actual, $Expected) {
    if ($Actual -cne $Expected) { throw "Expected [$Expected], got [$Actual]" }
}
function Assert-Throws([scriptblock]$Action) {
    $thrown = $false
    try { & $Action | Out-Null } catch { $thrown = $true }
    Assert-Equal $thrown $true
}
function Test-Case([string]$Name, [scriptblock]$Action) {
    try {
        & $Action
        $script:Passed++
        Write-Host "PASS $Name"
    } catch {
        $script:Failed++
        Write-Host "FAIL $Name : $($_.Exception.Message) at $($_.InvocationInfo.ScriptLineNumber)"
    }
}
function New-Fixture {
    $script:FixtureNumber++
    $dir = Join-Path $testRoot ([string]$script:FixtureNumber)
    [IO.Directory]::CreateDirectory((Join-Path $dir 'alerts')) | Out-Null
    $path = Join-Path $dir 'config.json'
    @{
        PublicUrl = 'http://127.0.0.1:1'
        Distribution = 'Test Linux'
        AlertDirectory = (Join-Path $dir 'alerts')
        StateDirectory = (Join-Path $dir 'state')
    } | ConvertTo-Json | Set-Content -LiteralPath $path -Encoding UTF8
    return Read-WatchConfig $path
}
function Invoke-TestCycle($Config, $Wsl = 'running', $Front = 200, $Health = 200, $BodyOk = $true) {
    $wslProbe = { param($c) return $Wsl }.GetNewClosure()
    $httpProbe = {
        param($c)
        return @{ FrontStatus = $Front; HealthStatus = $Health; HealthBodyOk = $BodyOk }
    }.GetNewClosure()
    Invoke-WatchCycle $Config -WslProbe $wslProbe -HttpProbe $httpProbe -WakeAction {
        param($c)
        $script:WakeCalls++
        return $true
    }
}
function Alert-Path($Config) { Join-Path $Config.AlertDirectory $script:WatchAlertName }

$server = $null
try {
    Test-Case 'healthy creates no notice; auto start defaults to false' {
        $c = New-Fixture
        Assert-Equal $c.AutoStartWsl $false
        Assert-Equal (Invoke-TestCycle $c).Healthy $true
        Assert-Equal (Test-Path -LiteralPath (Alert-Path $c)) $false
    }
    Test-Case 'stopped WSL is detected even when HTTP returns 200' {
        $c = New-Fixture
        Assert-Equal (Invoke-TestCycle $c stopped).AlertAction 'none'
        Assert-Equal (Invoke-TestCycle $c stopped).AlertAction 'notify'
        Assert-Equal (Test-Path -LiteralPath (Alert-Path $c)) $true
        Assert-Equal $script:WakeCalls 0
    }
    Test-Case 'same outage across independent cycles does not rewrite notice' {
        $c = New-Fixture
        $null = Invoke-TestCycle $c stopped 0 0
        $null = Invoke-TestCycle $c stopped 0 0
        $p = Alert-Path $c
        $before = [IO.File]::ReadAllText($p)
        $stamp = ([datetime]'2001-01-01T00:00:00Z').ToUniversalTime()
        [IO.File]::SetLastWriteTimeUtc($p, $stamp)
        Assert-Equal (Invoke-TestCycle $c stopped 502 503).AlertAction 'none'
        Assert-Equal ([IO.File]::ReadAllText($p)) $before
        Assert-Equal ([IO.File]::GetLastWriteTimeUtc($p)) $stamp
        Remove-Item -LiteralPath $p
        $null = Invoke-TestCycle $c stopped 0 0
        Assert-Equal (Test-Path -LiteralPath $p) $false
    }
    Test-Case 'recovery clears only the owned notice and permits another incident' {
        $c = New-Fixture
        $other = Join-Path $c.AlertDirectory 'other-monitor.txt'
        Set-Content -LiteralPath $other -Value 'leave this'
        $null = Invoke-TestCycle $c running 502 503
        $null = Invoke-TestCycle $c running 502 503
        Assert-Equal (Invoke-TestCycle $c).AlertAction 'clear'
        Assert-Equal (Test-Path -LiteralPath (Alert-Path $c)) $false
        Assert-Equal (Test-Path -LiteralPath $other) $true
        $null = Invoke-TestCycle $c running 502 503
        Assert-Equal (Invoke-TestCycle $c running 502 503).AlertAction 'notify'
    }
    Test-Case 'changing failure causes cannot postpone notice indefinitely' {
        $c = New-Fixture
        $null = Invoke-TestCycle $c running 502 200
        Assert-Equal (Invoke-TestCycle $c stopped 200 200).AlertAction 'notify'
        Assert-Equal (Invoke-TestCycle $c running 502 200).AlertAction 'notify'
        Assert-Equal (Invoke-TestCycle $c stopped 200 200).AlertAction 'none'
        Assert-Equal (@(Get-ChildItem -LiteralPath $c.AlertDirectory -File).Count) 1
    }
    Test-Case 'HTTP 200 with an invalid health body is not healthy' {
        $c = New-Fixture
        $null = Invoke-TestCycle $c running 200 200 $false
        Assert-Equal (Invoke-TestCycle $c running 200 200 $false).AlertAction 'notify'
    }
    Test-Case 'unknown WSL state is notified but never auto-started' {
        $c = New-Fixture
        $c.AutoStartWsl = $true
        $before = $script:WakeCalls
        $null = Invoke-TestCycle $c unknown
        Assert-Equal (Invoke-TestCycle $c unknown).AlertAction 'notify'
        Assert-Equal $script:WakeCalls $before
    }
    Test-Case 'optional wake occurs once after threshold; HTTP failure alone cannot wake' {
        $c = New-Fixture
        $c.AutoStartWsl = $true
        $before = $script:WakeCalls
        $null = Invoke-TestCycle $c running 0 0
        $null = Invoke-TestCycle $c running 0 0
        Assert-Equal $script:WakeCalls $before
        $null = Invoke-TestCycle $c
        $null = Invoke-TestCycle $c stopped 0 0
        Assert-Equal $script:WakeCalls $before
        $r = Invoke-TestCycle $c stopped 0 0
        Assert-Equal $r.WakeResult 'requested'
        Assert-Equal $r.Healthy $false
        $null = Invoke-TestCycle $c stopped 0 0
        Assert-Equal $script:WakeCalls ($before + 1)
    }
    Test-Case 'failed wake is persisted and is not retried until full recovery' {
        $c = New-Fixture
        $c.AutoStartWsl = $true
        $c.FailureThreshold = 1
        $script:FailedWakeCalls = 0
        $wake = { param($c) $script:FailedWakeCalls++; throw 'synthetic' }
        $probe = { param($c) @{ FrontStatus = 0; HealthStatus = 0; HealthBodyOk = $false } }
        $r = Invoke-WatchCycle $c -WslProbe { 'stopped' } -HttpProbe $probe -WakeAction $wake
        Assert-Equal $r.WakeResult 'failed'
        $null = Invoke-WatchCycle $c -WslProbe { 'stopped' } -HttpProbe $probe -WakeAction $wake
        Assert-Equal $script:FailedWakeCalls 1
    }
    Test-Case 'corrupt persistent state fails closed without wake or clearing alerts' {
        $c = New-Fixture
        $c.AutoStartWsl = $true
        $null = Invoke-TestCycle $c
        Set-Content -LiteralPath (Join-Path $c.StateDirectory 'state.json') -Value '{broken'
        Set-Content -LiteralPath (Alert-Path $c) -Value 'keep'
        $before = $script:WakeCalls
        Assert-Throws { Invoke-TestCycle $c stopped }
        Assert-Equal $script:WakeCalls $before
        Assert-Equal ([IO.File]::ReadAllText((Alert-Path $c)).Trim()) 'keep'
    }
    Test-Case 'overlapping cycles do not update shared state' {
        $c = New-Fixture
        $null = Invoke-TestCycle $c
        $lock = [IO.File]::Open((Join-Path $c.StateDirectory 'watch.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
        try { Assert-Throws { Invoke-TestCycle $c stopped } } finally { $lock.Dispose() }
    }
    Test-Case 'URL, paths, unknown settings, booleans and numeric limits are validated' {
        $c = New-Fixture
        $path = Join-Path (Split-Path $c.StateDirectory -Parent) 'config.json'
        $base = [IO.File]::ReadAllText($path)
        foreach ($change in @(
            @{ PublicUrl = 'https://user:pass@example.invalid/' },
            @{ PublicUrl = 'http://example.invalid' },
            @{ PublicUrl = 'https://example.invalid/private?token=secret' },
            @{ AlertDirectory = '\\wsl.localhost\Test\alerts' },
            @{ StateDirectory = 'relative' },
            @{ AutoStartWsl = 'false' },
            @{ AutoStartWSLL = $true },
            @{ FailureThreshold = 0 },
            @{ TimeoutSeconds = 31 }
        )) {
            $cfg = $base | ConvertFrom-Json
            foreach ($key in $change.Keys) { $cfg | Add-Member $key $change[$key] -Force }
            $cfg | ConvertTo-Json | Set-Content -LiteralPath $path -Encoding UTF8
            Assert-Throws { Read-WatchConfig $path }
        }
    }
    Test-Case 'configuration itself must use a local absolute path' {
        $c = New-Fixture
        $dir = Split-Path $c.StateDirectory -Parent
        $old = [Environment]::CurrentDirectory
        try {
            [Environment]::CurrentDirectory = $dir
            Assert-Throws { Read-WatchConfig 'config.json' }
        } finally { [Environment]::CurrentDirectory = $old }
    }
    Test-Case 'configuration JSON requires an object rather than a single-element array' {
        $c = New-Fixture
        $path = Join-Path (Split-Path $c.StateDirectory -Parent) 'config.json'
        $body = [IO.File]::ReadAllText($path)
        Set-Content -LiteralPath $path -Value ('[' + $body + ']') -Encoding UTF8
        Assert-Throws { Read-WatchConfig $path }
    }
    Test-Case 'WSL list parser handles UTF-16 NULs, exact names and lookup errors' {
        $installed = "Test Linux`r`nOther`r`n"
        $running = "Other`r`nTest Linux-other`r`n"
        $runner = {
            param($Arguments, $TimeoutSeconds)
            $s = if ($Arguments -contains '--running') { $running } else { $installed }
            @{ ExitCode = 0; TimedOut = $false; Output = $s }
        }.GetNewClosure()
        Assert-Equal (Get-WatchWslState 'Test Linux' -Runner $runner) 'stopped'
        Assert-Equal (Get-WatchWslState 'Missing' -Runner $runner) 'unknown'
        $runner = { @{ ExitCode = 0; TimedOut = $false; Output = "T`0e`0s`0t`0 `0L`0i`0n`0u`0x`0`r`0`n`0" } }
        Assert-Equal (Get-WatchWslState 'Test Linux' -Runner $runner) 'running'
        Assert-Equal (Get-WatchWslState 'Test Linux' -Runner { @{ ExitCode = 1; TimedOut = $false; Output = '' } }) 'unknown'
        Assert-Equal (Get-WatchWslState 'Test Linux' -Runner { @{ ExitCode = 0; TimedOut = $true; Output = '' } }) 'unknown'
    }
    Test-Case 'WSL observation uses list only; optional wake uses fixed true command' {
        $script:Calls = @()
        $runner = {
            param($Arguments, $TimeoutSeconds)
            $script:Calls += ,$Arguments
            @{ ExitCode = 0; TimedOut = $false; Output = 'Test Linux' }
        }
        Assert-Equal (Get-WatchWslState 'Test Linux' -Runner $runner) 'running'
        Assert-Equal ($script:Calls[0] -join ' ') '--list --quiet'
        Assert-Equal ($script:Calls[1] -join ' ') '--list --running --quiet'
        Assert-Equal (Start-WatchWsl 'Test Linux' -Runner $runner) $true
        Assert-Equal ($script:Calls[2] -join '|') '--distribution|Test Linux|--exec|/bin/true'
    }
    Test-Case 'documented task definition can be built without registering a task' {
        $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        $action = New-ScheduledTaskAction -Execute (Join-Path $PSHOME 'powershell.exe') -Argument '-NoProfile' -WorkingDirectory $testRoot
        $repeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
        $logon = New-ScheduledTaskTrigger -AtLogOn -User $user
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
        $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
            -ExecutionTimeLimit (New-TimeSpan -Minutes 3) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
        $definition = New-ScheduledTask -Action $action -Trigger @($repeat, $logon) -Principal $principal -Settings $settings
        Assert-Equal $definition.Triggers.Count 2
        Assert-Equal $repeat.Repetition.Interval 'PT5M'
        Assert-Equal ([string]::IsNullOrEmpty($repeat.Repetition.Duration)) $true
        Assert-Equal ([string]$definition.Principal.LogonType) 'Interactive'
        Assert-Equal ([string]$definition.Principal.RunLevel) 'Limited'
        Assert-Equal ([string]$definition.Settings.MultipleInstances) 'IgnoreNew'
        Assert-Equal $definition.Settings.ExecutionTimeLimit 'PT3M'
        Assert-Equal $definition.Settings.WakeToRun $false
    }

    # Real Windows loopback HTTP, without URL ACL registration or external requests.
    $serverDir = Join-Path $testRoot 'http'
    [IO.Directory]::CreateDirectory($serverDir) | Out-Null
    Set-Content -LiteralPath (Join-Path $serverDir 'mode') -Value 'healthy'
    $server = Start-Job -ArgumentList $serverDir -ScriptBlock {
        param($dir)
        $listener = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback, 0)
        $listener.Start()
        [IO.File]::WriteAllText((Join-Path $dir 'port'), [string]$listener.LocalEndpoint.Port)
        try {
            while ($true) {
                $client = $listener.AcceptTcpClient()
                try {
                    $stream = $client.GetStream()
                    $reader = New-Object IO.StreamReader($stream)
                    $request = $reader.ReadLine()
                    while ($reader.ReadLine()) { }
                    $mode = [IO.File]::ReadAllText((Join-Path $dir 'mode')).Trim()
                    $code = if ($mode -eq 'down') { '503 Unavailable' } elseif ($mode -eq 'redirect') { '302 Found' } else { '200 OK' }
                    $body = if ($request -like 'GET /api/health *' -and $mode -eq 'array-health') {
                        '[{"status":"healthy","db":"disconnected"},{"status":"unhealthy","db":"connected"}]'
                    } elseif ($request -like 'GET /api/health *' -and $mode -eq 'array-fields') {
                        '{"status":["healthy","unhealthy"],"db":["connected","disconnected"]}'
                    } elseif ($request -like 'GET /api/health *' -and $mode -eq 'single-array') {
                        '[{"status":"healthy","db":"connected"}]'
                    } elseif ($request -like 'GET /api/health *' -and $mode -ne 'bad-health') {
                        '{"status":"healthy","db":"connected"}'
                    } else { '<html>test</html>' }
                    if ($mode -eq 'slow') { Start-Sleep -Seconds 3 }
                    $bytes = [Text.Encoding]::ASCII.GetBytes("HTTP/1.1 $code`r`nConnection: close`r`nLocation: http://127.0.0.1:1/`r`nContent-Length: $($body.Length)`r`n`r`n$body")
                    $stream.Write($bytes, 0, $bytes.Length)
                } catch { } finally { $client.Dispose() }
            }
        } finally { $listener.Stop() }
    }
    $deadline = [datetime]::UtcNow.AddSeconds(15)
    while (!(Test-Path -LiteralPath (Join-Path $serverDir 'port')) -and [datetime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 100 }
    if (!(Test-Path -LiteralPath (Join-Path $serverDir 'port'))) { throw 'Loopback server did not start' }
    $port = [IO.File]::ReadAllText((Join-Path $serverDir 'port'))
    Test-Case 'real HTTP detects healthy, failure, invalid body, redirect and recovery' {
        $c = New-Fixture
        $c.PublicUrl = "http://127.0.0.1:$port"
        $c.FailureThreshold = 1
        foreach ($mode in @('healthy', 'down', 'bad-health', 'redirect', 'healthy')) {
            Set-Content -LiteralPath (Join-Path $serverDir 'mode') -Value $mode
            $r = Invoke-WatchCycle $c -WslProbe { 'running' }
            Assert-Equal $r.Healthy ($mode -eq 'healthy')
            Assert-Equal (Test-Path -LiteralPath (Alert-Path $c)) ($mode -ne 'healthy')
        }
    }
    Test-Case 'HTTP health requires one object with scalar status and database fields' {
        $c = New-Fixture
        $c.PublicUrl = "http://127.0.0.1:$port"
        $c.FailureThreshold = 1
        foreach ($mode in @('array-health', 'array-fields', 'single-array')) {
            Set-Content -LiteralPath (Join-Path $serverDir 'mode') -Value $mode
            $r = Invoke-WatchCycle $c -WslProbe { 'running' }
            Assert-Equal $r.HealthBodyOk $false
            Assert-Equal $r.Healthy $false
            Assert-Equal (Test-Path -LiteralPath (Alert-Path $c)) $true
        }
    }
    Test-Case 'HTTP timeout is bounded on a slow loopback server' {
        $c = New-Fixture
        $c.PublicUrl = "http://127.0.0.1:$port"
        $c.TimeoutSeconds = 1
        Set-Content -LiteralPath (Join-Path $serverDir 'mode') -Value 'slow'
        $timer = [Diagnostics.Stopwatch]::StartNew()
        $r = Get-WatchHttpState $c
        Assert-Equal $r.HealthBodyOk $false
        Assert-Equal ($timer.Elapsed.TotalSeconds -lt 5) $true
    }
    Test-Case 'native process timeout is bounded' {
        $timer = [Diagnostics.Stopwatch]::StartNew()
        $r = Invoke-WatchProcess -FilePath (Join-Path $PSHOME 'powershell.exe') -Arguments @('-NoProfile', '-NonInteractive', '-Command', 'Start-Sleep -Seconds 10') -TimeoutSeconds 1 -UnicodeOutput $false
        Assert-Equal $r.TimedOut $true
        Assert-Equal ($timer.Elapsed.TotalSeconds -lt 5) $true
    }
    Test-Case 'entry script on Windows temp uses real WSL list and an unused loopback port' {
        $c = New-Fixture
        $actual = Invoke-WatchProcess -FilePath (Join-Path $env:WINDIR 'System32/wsl.exe') -Arguments @('--list', '--running', '--quiet') -TimeoutSeconds 10
        Assert-Equal $actual.ExitCode 0
        $names = @(ConvertFrom-WatchWslList $actual.Output)
        Assert-Equal ($names.Count -gt 0) $true
        $path = Join-Path (Split-Path $c.StateDirectory -Parent) 'config.json'
        $cfg = [IO.File]::ReadAllText($path) | ConvertFrom-Json
        $socket = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback, 0)
        $socket.Start()
        $unusedPort = $socket.LocalEndpoint.Port
        $socket.Stop()
        $cfg.Distribution = $names[0]
        $cfg.PublicUrl = "http://127.0.0.1:$unusedPort"
        $cfg | ConvertTo-Json | Set-Content -LiteralPath $path -Encoding UTF8
        $copy = Join-Path $testRoot 'windows_watch.ps1'
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot '../windows_watch.ps1') -Destination $copy
        1..3 | ForEach-Object {
            $out = & (Join-Path $PSHOME 'powershell.exe') -NoLogo -NoProfile -NonInteractive -File $copy -ConfigPath $path
            Assert-Equal $LASTEXITCODE 1
            $r = ($out -join "`n") | ConvertFrom-Json
            Assert-Equal $r.WslState 'running'
            Assert-Equal $r.AlertAction $(if ($_ -eq 2) { 'notify' } else { 'none' })
        }
        Assert-Equal (@(Get-ChildItem -LiteralPath $c.AlertDirectory -File).Count) 1

        # Use the running synthetic server for a real entry-point recovery.
        Set-Content -LiteralPath (Join-Path $serverDir 'mode') -Value 'healthy'
        $cfg.PublicUrl = "http://127.0.0.1:$port"
        $cfg | ConvertTo-Json | Set-Content -LiteralPath $path -Encoding UTF8
        $out = & (Join-Path $PSHOME 'powershell.exe') -NoProfile -NonInteractive -File $copy -ConfigPath $path
        Assert-Equal $LASTEXITCODE 0
        $r = ($out -join "`n") | ConvertFrom-Json
        Assert-Equal $r.Healthy $true
        Assert-Equal $r.AlertAction 'clear'
        Assert-Equal (@(Get-ChildItem -LiteralPath $c.AlertDirectory -File).Count) 0
    }
} finally {
    if ($null -ne $server) { Stop-Job $server; Remove-Job $server }
    $env:TEMP = $previousTemp
    $env:TMP = $previousTmp
    $env:PSModuleAnalysisCachePath = $previousCache
    Remove-Item -LiteralPath $testRoot -Recurse -Force
}
Write-Host "RESULT passed=$script:Passed failed=$script:Failed"
if ($script:Failed -gt 0) { exit 1 }
exit 0
