[CmdletBinding(SupportsShouldProcess=$true)]
param([int]$Port = 0, [string]$ConfigPath = (Join-Path $PSScriptRoot 'server_config.json'))
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()

try {
    if ($Port -eq 0) {
        $currentPort = 8000
        if (Test-Path -LiteralPath $configPath) {
            $currentPort = [int]((Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json).port)
        }
        Write-Host 'Настройка доступа к ЕГЭ-Практикуму из локальной сети.'
        $answer = Read-Host "Порт сервера (Enter = $currentPort; можно выбрать 8001 или 8080)"
        $Port = if ([string]::IsNullOrWhiteSpace($answer)) { $currentPort } else { [int]$answer }
    }
    if ($Port -lt 1 -or $Port -gt 65535) { throw 'Порт должен быть от 1 до 65535.' }

    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    if (-not $WhatIfPreference -and -not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        Write-Host 'Для правила брандмауэра Windows нужны права администратора. Подтвердите запрос Windows.'
        $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"{0}"' -f $PSCommandPath), '-Port', $Port, '-ConfigPath', ('"{0}"' -f $ConfigPath))
        $process = Start-Process powershell.exe -Verb RunAs -ArgumentList $arguments -Wait -PassThru
        exit $process.ExitCode
    }

    if (-not $PSCmdlet.ShouldProcess("TCP $Port, Private/Domain, LocalSubnet", 'Настроить правило Windows и сохранить порт приложения')) {
        Write-Host 'Предварительный просмотр: настройки не изменены.'
        return
    }
    $ruleName = "EGE-Praktikum-TCP-$Port"
    $existing = Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue
    if ($existing) {
        $existing | Set-NetFirewallRule -Enabled True -Direction Inbound -Action Allow -Profile Private,Domain -RemoteAddress LocalSubnet
        $existing | Get-NetFirewallPortFilter | Set-NetFirewallPortFilter -Protocol TCP -LocalPort $Port -RemotePort Any
    } else {
        New-NetFirewallRule -Name $ruleName -DisplayName "ЕГЭ-Практикум TCP $Port (локальная сеть)" -Direction Inbound -Action Allow -Enabled True -Protocol TCP -LocalPort $Port -RemoteAddress LocalSubnet -Profile Private,Domain | Out-Null
    }
    $null = [IO.Directory]::CreateDirectory((Split-Path -Parent $ConfigPath))
    @{port = $Port} | ConvertTo-Json | Set-Content -LiteralPath $ConfigPath -Encoding UTF8
    Write-Host "Готово: разрешён входящий TCP $Port из локальной подсети для частного и доменного профилей."
    Write-Host 'Остановите старый сервер и запустите приложение снова. Если задан EGE_PORT, он имеет приоритет над файлом.'
    Write-Host 'Возможные адреса для учеников:'
    Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | ForEach-Object { Write-Host "  http://$($_.IPAddress):$Port" }
    $public = Get-NetConnectionProfile | Where-Object NetworkCategory -eq 'Public'
    if ($public) { Write-Warning 'Есть сеть с профилем «Общедоступная»: созданное правило на ней не действует. Для доверенной сети кабинета выберите профиль «Частная» в параметрах Windows или обратитесь к администратору.' }
    Write-Host 'Если доступ запрещён политикой школы, явным блокирующим правилом или сетевым оборудованием, требуется администратор сети.'
    Read-Host 'Нажмите Enter, чтобы закрыть окно'
} catch {
    Write-Host "Ошибка настройки сети: $($_.Exception.Message)" -ForegroundColor Red
    Read-Host 'Нажмите Enter, чтобы закрыть окно'
    exit 1
}
