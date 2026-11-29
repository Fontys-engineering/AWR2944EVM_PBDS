[CmdletBinding()]
param(
    [Alias('p')][string]$Port = $env:RADAR_PORT,
    [Alias('b')][ValidateRange(1, 10000000)][int]$Baud = 115200,
    [Alias('f')][string]$Config,
    [Alias('t')][ValidateRange(0.0, 600.0)][double]$TimeoutSeconds = 0,
    [ValidateRange(0, 1000)][int]$CharacterDelayMs = 1,
    [ValidateRange(0, 10000)][int]$ReplyDelayMs = 100,
    [Alias('k')][switch]$KeepGoing,
    [Alias('h')][switch]$Help,
    [Parameter(Position = 0)][string]$Command
)

function Send-RadarCommand($Serial, [string]$Text, [double]$Timeout,
                           [int]$CharacterDelay, [int]$ReplyDelay) {
    Write-Host "> $Text"
    if ($CharacterDelay -eq 0) {
        $Serial.Write($Text + "`n")
    } else {
        # The radar UART can lose characters if sent back to back.
        foreach ($character in $Text.ToCharArray()) {
            $Serial.Write([string]$character)
            Start-Sleep -Milliseconds $CharacterDelay
        }
        $Serial.Write("`n")
    }

    $clock = if ($Timeout -gt 0) { [Diagnostics.Stopwatch]::StartNew() }
    $line = [Text.StringBuilder]::new()
    $result = 'Timeout'
    while (-not $clock -or $clock.Elapsed.TotalSeconds -lt $Timeout) {
        # Keep reads interruptible with Ctrl+C while waiting for a reply.
        $readTimeoutMs = 250
        if ($clock) {
            $remainingMs = ($Timeout * 1000) - $clock.Elapsed.TotalMilliseconds
            $readTimeoutMs = [Math]::Min($readTimeoutMs,
                [Math]::Max(1, [int][Math]::Ceiling($remainingMs)))
        }
        $Serial.ReadTimeout = $readTimeoutMs
        try {
            $byte = $Serial.ReadByte()
        } catch {
            if ($_.Exception.GetBaseException() -is [TimeoutException]) { continue }
            throw
        }
        if ($byte -ne 10) {
            if ($byte -ne 13) { [void]$line.Append([char]$byte) }
            continue
        }

        $reply = ($line.ToString() -replace '^(mmwDemo:/>\s*)+', '').Trim()
        [void]$line.Clear()
        if (-not $reply -or $reply -ceq $Text) { continue }

        Write-Host "  $reply"
        if ($reply -ceq 'Done') {
            $result = 'Done'
            break
        }
        if ($reply -match '^Error\s+-?\d+\s*$|is not recognized as a CLI command') {
            $result = 'Error'
            break
        }
    }

    if ($result -eq 'Timeout') {
        Write-Host "  No complete reply within $Timeout seconds."
    } elseif ($ReplyDelay -gt 0) {
        Start-Sleep -Milliseconds $ReplyDelay
    }
    return $result
}

function Send-RadarConfig($Serial, [string[]]$Lines, [double]$Timeout,
                          [int]$CharacterDelay, [int]$ReplyDelay, [bool]$ContinueOnError) {
    $exitCode = 0
    foreach ($line in $Lines) {
        $text = ($line -replace '%.*$', '').Trim()
        if (-not $text) { continue }

        $result = Send-RadarCommand $Serial $text $Timeout $CharacterDelay $ReplyDelay
        if ($result -eq 'Done') { continue }

        $exitCode = 1
        if ($result -eq 'Timeout' -or -not $ContinueOnError) {
            Write-Host "Upload stopped at: $text"
            if ($result -eq 'Timeout') { return 2 }
            break
        }
    }
    return $exitCode
}

function Start-RadarPrompt($Serial, [double]$Timeout, [int]$CharacterDelay,
                           [int]$ReplyDelay, [bool]$ContinueOnError) {
    Write-Host 'Type a radar command, :load "path to config.cfg", or :quit.'
    while ($true) {
        $inputLine = Read-Host 'radar'
        if ($null -eq $inputLine) { return 0 }
        $text = $inputLine.Trim()
        if ($text -eq ':quit') { return 0 }
        if (-not $text) { continue }

        if ($text -match '^:load(?:\s+(.+))?$') {
            $path = ([string]$Matches[1]).Trim()
            if ($path -match '^"([^"]+)"$') { $path = $Matches[1] }
            if (-not $path) {
                Write-Host 'Usage: :load "path to config.cfg"'
                continue
            }
            try {
                $lines = Get-Content -LiteralPath $path -ErrorAction Stop
            } catch {
                Write-Host $_.Exception.Message
                continue
            }
            $status = Send-RadarConfig $Serial $lines $Timeout $CharacterDelay $ReplyDelay $ContinueOnError
            if ($status -eq 2) { return 1 }
            if ($status -eq 0) { Write-Host 'Config uploaded.' }
            continue
        }

        $result = Send-RadarCommand $Serial $text $Timeout $CharacterDelay $ReplyDelay
        if ($result -eq 'Timeout') { return 1 }
    }
}

if ($MyInvocation.InvocationName -eq '.') { return }

if ($Help) {
    Write-Host @'
AWR2944 radar CLI for Windows

  radar_cli_windows.cmd                                     Interactive prompt
  radar_cli_windows.cmd -p COM6 enetStats                   Single command
  radar_cli_windows.cmd -p COM6 "enetTestMode 2"             Quote commands with arguments
  radar_cli_windows.cmd -p COM6 -f ..\FREAK\DIFFER_campaign\cfg\plasma.cfg Upload a config

Options: -p port, -b baud (115200), -t reply timeout in seconds (default 0, wait indefinitely),
         -k continue after a radar Error during upload, -h help.
The port defaults to RADAR_PORT or the detected XDS110 Application/User UART.
At the interactive prompt, type :load "path to config.cfg" to upload a file.
Press Ctrl+C to cancel while waiting for a reply.
'@
    exit 0
}

$serial = $null
$exitCode = 0
try {
    if ($Config -and $Command) {
        throw 'Specify a config file or a single command.'
    }
    if ($Config) {
        $lines = Get-Content -LiteralPath $Config -ErrorAction Stop
    }
    if (-not $Port) {
        $ports = @(Get-CimInstance Win32_SerialPort -ErrorAction Stop |
            Where-Object { $_.Name -like '*XDS110*Application*UART*' } |
            Select-Object -ExpandProperty DeviceID)
        if ($ports.Count -ne 1) {
            throw 'Could not select a single XDS110 Application/User UART. Specify -p followed by your CLI COM port.'
        }
        $Port = $ports[0]
    }

    $serial = [System.IO.Ports.SerialPort]::new($Port, $Baud)
    $serial.WriteTimeout = [System.IO.Ports.SerialPort]::InfiniteTimeout
    $serial.Open()
    $serial.DiscardInBuffer()
    Write-Host "Radar CLI on $Port at $Baud baud."

    if ($Config) {
        $status = Send-RadarConfig $serial $lines $TimeoutSeconds $CharacterDelayMs $ReplyDelayMs $KeepGoing.IsPresent
        if ($status -ne 0) { $exitCode = 1 }
    } elseif ($Command) {
        if ((Send-RadarCommand $serial $Command.Trim() $TimeoutSeconds $CharacterDelayMs $ReplyDelayMs) -ne 'Done') {
            $exitCode = 1
        }
    } else {
        $exitCode = Start-RadarPrompt $serial $TimeoutSeconds $CharacterDelayMs $ReplyDelayMs $KeepGoing.IsPresent
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    if ($serial -and -not $serial.IsOpen) {
        [Console]::Error.WriteLine('Check the CLI COM port and close any other serial terminal using it.')
    }
    $exitCode = 1
} finally {
    if ($serial) { $serial.Dispose() }
}
exit $exitCode
