$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
[Windows.Forms.Application]::SetCompatibleTextRenderingDefault($false)

$worker = {
    param($mode, $data, $app, $payload, $exe, $messages, $archive)
    $ErrorActionPreference = 'Stop'
    $log = Join-Path $data 'setup.log'
    $pythonDir = Join-Path $data 'python-3.12-x64'
    $newVenv = Join-Path $data 'venv-launcher-py312-x64'
    $marker = Join-Path $app 'verified-python.txt'

    function Write-Log($line) {
        [IO.File]::AppendAllText($log, "$line`r`n", [Text.Encoding]::UTF8)
    }

    function Stage($line) {
        Write-Log $line
        $messages.Enqueue($line)
    }

    function Quote-Argument([string]$value) {
        '"' + ($value -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"'
    }

    function Invoke-Python($path, [string[]]$arguments, [switch]$quiet) {
        $info = New-Object Diagnostics.ProcessStartInfo
        $info.FileName = $path
        $info.Arguments = (($arguments | ForEach-Object { Quote-Argument $_ }) -join ' ')
        $info.WorkingDirectory = $app
        $info.UseShellExecute = $false
        $info.CreateNoWindow = $true
        $info.RedirectStandardOutput = $true
        $info.RedirectStandardError = $true
        $info.StandardOutputEncoding = [Text.Encoding]::UTF8
        $info.StandardErrorEncoding = [Text.Encoding]::UTF8
        $child = [Diagnostics.Process]::Start($info)
        try {
            $stderr = $child.StandardError.ReadToEndAsync()
            $output = New-Object 'Collections.Generic.List[string]'
            while ($null -ne ($line = $child.StandardOutput.ReadLine())) {
                if ($quiet) {
                    $output.Add($line)
                } else {
                    Write-Log $line
                    if ($line -match '^(Модель|Загружается модель|Проверяю|Подготавливаю модель)') {
                        $messages.Enqueue($line)
                    }
                }
            }
            $child.WaitForExit()
            $errors = $stderr.GetAwaiter().GetResult()
            if ($errors -and (-not $quiet -or $child.ExitCode -ne 0)) { Write-Log $errors.Trim() }
            if ($child.ExitCode -ne 0) {
                $detail = ([string]$errors).Trim() -split '`n' | Select-Object -Last 1
                throw "Код завершения $($child.ExitCode). $detail"
            }
            if ($quiet) { return ($output -join "`n").Trim() }
        } finally {
            $child.Dispose()
        }
    }

    function Test-Python($path, [switch]$venv) {
        if (-not $path -or -not (Test-Path -LiteralPath $path -PathType Leaf)) { return $false }
        if ($venv -and -not (Test-Path -LiteralPath (Join-Path (Split-Path $path) 'pythonw.exe'))) {
            return $false
        }
        try {
            $testCode = "import sys, sysconfig; print(int(sys.version_info[:2] == (3,12) and sysconfig.get_platform() == 'win-amd64'))"
            return ((Invoke-Python $path @('-I','-X','utf8','-c',$testCode) -quiet) -eq '1')
        } catch { return $false }
    }

    function Find-RegisteredPython {
        $options = @((Join-Path $pythonDir 'python.exe'),
            (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'),
            (Join-Path $env:ProgramFiles 'Python312\python.exe'))
        foreach ($hive in @('CurrentUser','LocalMachine')) {
            $registry = [Microsoft.Win32.RegistryKey]::OpenBaseKey($hive, 'Registry64')
            try {
                $key = $registry.OpenSubKey('Software\Python\PythonCore\3.12\InstallPath')
                if ($key) {
                    try {
                        $registered = $key.GetValue('ExecutablePath')
                        $folder = $key.GetValue('')
                        if ($registered) { $options += $registered }
                        if ($folder) { $options += (Join-Path $folder 'python.exe') }
                    } finally { $key.Dispose() }
                }
            } finally { $registry.Dispose() }
        }
        foreach ($path in $options | Select-Object -Unique) {
            if (Test-Python $path) { return $path }
        }
    }

    function Test-Redist {
        # The architecture suffix denotes the x64 runtime consumed by Python.
        foreach ($view in @('Registry64','Registry32')) {
            $registry = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', $view)
            try {
                $key = $registry.OpenSubKey('SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64')
                if ($key) {
                    try {
                        if ($key.GetValue('Installed') -eq 1 -and $key.GetValue('Minor') -ge 40) {
                            return $true
                        }
                    } finally { $key.Dispose() }
                }
            } finally { $registry.Dispose() }
        }
        return $false
    }

    function Test-Argos {
        $root = $env:GAME_TRANSLATOR_DATA
        if (-not $root) { $root = $data }
        $model = Join-Path $root 'models\argos-en_ru-1.9'
        foreach ($file in @('metadata.json','sentencepiece.model','model\model.bin','model\config.json')) {
            if (-not (Test-Path -LiteralPath (Join-Path $model $file) -PathType Leaf)) { return $false }
        }
        try {
            $meta = Get-Content -LiteralPath (Join-Path $model 'metadata.json') -Encoding UTF8 -Raw | ConvertFrom-Json
            return ($meta.from_code -eq 'en' -and $meta.to_code -eq 'ru')
        } catch { return $false }
    }

    function Get-Plan {
        $environment = $null
        foreach ($folder in @($newVenv, (Join-Path $data 'venv-py312-x64'),
                               (Join-Path (Split-Path $exe) '.venv'))) {
            $candidate = Join-Path $folder 'Scripts\python.exe'
            if (Test-Python $candidate -venv) {
                $environment = $candidate
                break
            }
        }
        $base = $null
        if (-not $environment) { $base = Find-RegisteredPython }
        $probe = $null
        if ($environment) {
            $probe = Invoke-Python $environment @('-E','-s','-X','utf8','setup_probe.py') -quiet | ConvertFrom-Json
        }
        return @{
            environment = $environment
            base = $base
            downloadPython = (-not $environment -and -not $base)
            redist = -not (Test-Redist)
            packages = (-not $probe -or $probe.packages.Count -gt 0)
            capture = (-not $probe -or $probe.capture.Count -gt 0)
            ocr = (-not $probe -or -not $probe.ocr)
            model = if ($probe) { -not $probe.model } else { -not (Test-Argos) }
        }
    }

    function Install-Vendor($url, $name, $publisher, [string[]]$arguments, [switch]$elevated) {
        $download = Join-Path $data ('setup-download-' + [Guid]::NewGuid().ToString('N'))
        [void][IO.Directory]::CreateDirectory($download)
        $file = Join-Path $download $name
        try {
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest -Uri $url -OutFile $file -UseBasicParsing -TimeoutSec 120
            $signature = Get-AuthenticodeSignature -LiteralPath $file
            if ($signature.Status -ne 'Valid' -or
                $signature.SignerCertificate.GetNameInfo('SimpleName', $false) -ne $publisher) {
                throw "Windows не подтвердила цифровую подпись издателя $publisher."
            }
            $parameters = @{
                FilePath = $file
                ArgumentList = (($arguments | ForEach-Object { Quote-Argument $_ }) -join ' ')
                PassThru = $true
                Wait = $true
            }
            if ($elevated) {
                $parameters.Verb = 'RunAs'
            } else {
                $parameters.WindowStyle = 'Hidden'
            }
            $installer = Start-Process @parameters
            try {
                $code = $installer.ExitCode
            } finally {
                $installer.Dispose()
            }
            Write-Log "$name — код завершения $code"
            if ($code -eq 3010 -or $code -eq 1641) {
                throw 'Windows просит перезагрузку. Перезагрузите Windows и снова откройте Game Translator.'
            }
            if ($code -ne 0 -and -not ($elevated -and (Test-Redist))) {
                throw "Не удалось установить $name (код $code)."
            }
        } finally {
            Remove-Item -LiteralPath $download -Recurse -Force -ErrorAction SilentlyContinue
        }
    }

    function Open-Translator($environment) {
        $info = New-Object Diagnostics.ProcessStartInfo
        $info.FileName = Join-Path (Split-Path $environment) 'pythonw.exe'
        $info.Arguments = '-E -s -X utf8 main.py'
        $info.WorkingDirectory = $app
        $info.UseShellExecute = $false
        $child = [Diagnostics.Process]::Start($info)
        $child.Dispose()
    }

    function Confirm-Setup($environment, $selectedArchive, [switch]$offline) {
        $arguments = @('-E','-s','-X','utf8','-u','setup_models.py')
        if ($selectedArchive) { $arguments += @('--archive',$selectedArchive) }
        if ($offline) { $arguments += '--offline' }
        Invoke-Python $environment $arguments
        [IO.File]::WriteAllText($marker, $environment, [Text.Encoding]::UTF8)
    }

    try {
        if ($mode -eq 'check') {
            if (-not (Test-Path -LiteralPath (Join-Path $app 'main.py'))) {
                Stage 'Подготавливаю файлы приложения…'
                Add-Type -AssemblyName System.IO.Compression
                Add-Type -AssemblyName System.IO.Compression.FileSystem
                [void][IO.Directory]::CreateDirectory((Split-Path $app))
                $staging = "$app-staging-$([Guid]::NewGuid().ToString('N'))"
                [void][IO.Directory]::CreateDirectory($staging)
                $stream = [IO.MemoryStream]::new([Convert]::FromBase64String($payload))
                try {
                    $zip = [IO.Compression.ZipArchive]::new($stream)
                    try {
                        $destination = [IO.Path]::GetFullPath($staging + [IO.Path]::DirectorySeparatorChar)
                        foreach ($entry in $zip.Entries) {
                            $target = [IO.Path]::GetFullPath((Join-Path $staging $entry.FullName))
                            if (-not $target.StartsWith($destination, [StringComparison]::OrdinalIgnoreCase)) {
                                throw 'Некорректный путь во встроенном архиве.'
                            }
                            [void][IO.Directory]::CreateDirectory((Split-Path $target))
                            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $target)
                        }
                    } finally { $zip.Dispose() }
                    [IO.Directory]::Move($staging, $app)
                } finally {
                    $stream.Dispose()
                    if ([IO.Directory]::Exists($staging)) { [IO.Directory]::Delete($staging, $true) }
                }
            }
            $plan = Get-Plan
            if ($plan.redist -or $plan.downloadPython -or $plan.packages -or
                $plan.capture -or $plan.ocr -or $plan.model) {
                return @{ state = 'consent'; plan = $plan }
            }
            if (-not (Test-Path -LiteralPath $marker) -or
                [IO.File]::ReadAllText($marker) -ne $plan.environment) {
                Confirm-Setup $plan.environment $null -offline
            }
            Open-Translator $plan.environment
            return @{ state = 'done' }
        }

        if ((Get-Item -LiteralPath $log -ErrorAction SilentlyContinue).Length -gt 2MB) {
            Move-Item -LiteralPath $log -Destination "$log.old" -Force
        }
        Write-Log "=== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ==="
        $plan = Get-Plan
        if ($plan.redist) {
            Stage 'Устанавливаю Microsoft Visual C++ (может появиться запрос Windows)…'
            Install-Vendor 'https://aka.ms/vc14/vc_redist.x64.exe' 'vc_redist.x64.exe' 'Microsoft Corporation' @('/install','/quiet','/norestart') -elevated
        }
        if ($plan.downloadPython) {
            Stage 'Скачиваю и устанавливаю Python 3.12 x64…'
            Install-Vendor 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe' 'python-3.12.10-amd64.exe' 'Python Software Foundation' @(
                '/quiet', 'InstallAllUsers=0', "TargetDir=$pythonDir", 'Include_launcher=0',
                'Include_test=0', 'Include_doc=0', 'Include_tcltk=0', 'Include_pip=1',
                'PrependPath=0', 'AssociateFiles=0', 'Shortcuts=0')
            $plan.base = Find-RegisteredPython
            if (-not $plan.base) { throw 'Установщик завершился, но Python 3.12 x64 не найден.' }
        }
        if (-not $plan.environment) {
            Stage 'Создаю окружение Python для переводчика…'
            Invoke-Python $plan.base @('-I','-X','utf8','-m','venv',$newVenv)
            $plan.environment = Join-Path $newVenv 'Scripts\python.exe'
        }

        $pip = @('-E','-s','-X','utf8','-m','pip','--isolated','install','--no-input',
            '--disable-pip-version-check','--progress-bar','off','--timeout','25','--retries','2',
            '--only-binary=:all:','--index-url','https://pypi.org/simple')
        if ($plan.packages) {
            Stage 'Скачиваю библиотеки интерфейса, распознавания и перевода…'
            Invoke-Python $plan.environment ($pip + @('-r','requirements.txt'))
        }
        if ($plan.capture) {
            Stage 'Устанавливаю компонент захвата окна…'
            Invoke-Python $plan.environment ($pip + @('--no-deps','-r','requirements-capture.txt'))
        }
        Confirm-Setup $plan.environment $archive
        Open-Translator $plan.environment
        return @{ state = 'done' }
    } catch {
        $detail = $_.Exception.Message
        Write-Log ($_.ToString() + "`r`n" + $_.ScriptStackTrace)
        return @{ state = 'error'; message = $detail }
    }
}

function Start-Stage($mode) {
    $script:taskMode = $mode
    $script:stageClock = [Diagnostics.Stopwatch]::StartNew()
    $script:ps = [PowerShell]::Create()
    [void]$script:ps.AddScript($worker.ToString())
    foreach ($arg in @($mode,$data,$app,$payload,$exe,$messages,$script:archive)) {
        [void]$script:ps.AddArgument($arg)
    }
    $script:pending = $script:ps.BeginInvoke()
    $install.Enabled = $false
    $pick.Enabled = $false
    $close.Enabled = ($mode -ne 'install')
    $progress.Style = 'Marquee'
    $status.Text = if ($mode -eq 'check') { 'Проверяю компоненты на компьютере…' } else { 'Начинаю установку…' }
    $timer.Start()
}

function Set-ConsentText($plan) {
    $items = New-Object 'Collections.Generic.List[string]'
    if ($plan.downloadPython) { $items.Add('• Python 3.12 x64 (python.org, ~26 МБ)') }
    if ($plan.redist) { $items.Add('• Microsoft Visual C++ x64 (Microsoft, может запросить права администратора)') }
    if ($plan.packages) { $items.Add('• Библиотеки интерфейса, распознавания и перевода (PyPI)') }
    if ($plan.capture) { $items.Add('• Компонент захвата игрового окна (PyPI)') }
    if ($plan.ocr) { $items.Add('• Модели распознавания текста (RapidOCR, ~30 МиБ)') }
    if ($plan.model) {
        if ($script:archive) {
            $items.Add('• Модель перевода из файла ' + [IO.Path]::GetFileName($script:archive))
        } else {
            $items.Add('• Модель английский → русский (Argos Translate, ~187 МиБ)')
        }
    }
    $details.Text = (($items -join "`r`n") + "`r`n`r`nПосле установки перевод работает без интернета.")
}

function Invoke-Wizard {
    $form = New-Object Windows.Forms.Form
    $form.Text = 'Game Translator — первый запуск'
    try { $form.Icon = [Drawing.Icon]::ExtractAssociatedIcon($exe) } catch { }
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.Opacity = 0
    $form.MaximizeBox = $false
    $form.AutoScaleMode = 'Dpi'
    $form.ClientSize = [Drawing.Size]::new(650, 390)
    $form.Font = [Drawing.Font]::new('Segoe UI', 10)
    $form.BackColor = [Drawing.Color]::FromArgb(245, 247, 251)

    $title = New-Object Windows.Forms.Label
    $title.Text = 'Подготовка Game Translator'
    $title.Font = [Drawing.Font]::new('Segoe UI', 19, [Drawing.FontStyle]::Bold)
    $title.SetBounds(24, 18, 600, 43)

    $status = New-Object Windows.Forms.Label
    $status.SetBounds(25, 74, 600, 35)
    $status.AutoEllipsis = $true

    $details = New-Object Windows.Forms.TextBox
    $details.Multiline = $true
    $details.ReadOnly = $true
    $details.ScrollBars = 'Vertical'
    $details.BackColor = [Drawing.Color]::White
    $details.SetBounds(25, 112, 600, 163)

    $progress = New-Object Windows.Forms.ProgressBar
    $progress.SetBounds(25, 291, 600, 12)
    $progress.MarqueeAnimationSpeed = 25

    $logButton = New-Object Windows.Forms.LinkLabel
    $logButton.Text = 'Журнал'
    $logButton.SetBounds(25, 332, 75, 35)
    $logButton.TextAlign = 'MiddleLeft'
    $logButton.add_LinkClicked({
        $logPath = Join-Path $data 'setup.log'
        if (Test-Path -LiteralPath $logPath) {
            Start-Process -FilePath 'notepad.exe' -ArgumentList ('"' + $logPath + '"')
        }
    })

    $pick = New-Object Windows.Forms.Button
    $pick.Text = 'Указать файл модели…'
    $pick.SetBounds(102, 333, 194, 36)
    $pick.add_Click({
        $dialog = New-Object Windows.Forms.OpenFileDialog
        try {
            $dialog.Filter = 'Модель Argos Translate (*.argosmodel)|*.argosmodel'
            if ($dialog.ShowDialog($form) -eq 'OK') {
                $script:archive = $dialog.FileName
                Set-ConsentText $script:plan
            }
        } finally { $dialog.Dispose() }
    })

    $install = New-Object Windows.Forms.Button
    $install.Text = 'Скачать и установить'
    $install.SetBounds(305, 333, 203, 36)
    $install.add_Click({
        if ($script:action -eq 'retry') {
            $details.Clear()
            Start-Stage 'check'
        } else {
            Start-Stage 'install'
        }
    })
    $form.AcceptButton = $install

    $close = New-Object Windows.Forms.Button
    $close.Text = 'Закрыть'
    $close.SetBounds(518, 333, 107, 36)
    $close.add_Click({ $form.Close() })
    $form.Controls.AddRange(@($title,$status,$details,$progress,$logButton,$pick,$install,$close))

    $script:plan = $null
    $script:archive = $null
    $script:pending = $null
    $timer = New-Object Windows.Forms.Timer
    $timer.Interval = 120
    $timer.add_Tick({
        $message = $null
        while ($messages.TryDequeue([ref]$message)) { $status.Text = $message }
        if (-not $script:pending.IsCompleted) {
            if ($form.Opacity -eq 0 -and $script:stageClock.ElapsedMilliseconds -ge 850) {
                $form.Opacity = 1
            }
            return
        }
        $timer.Stop()
        $progress.Style = 'Blocks'
        $close.Enabled = $true
        try {
            $result = $script:ps.EndInvoke($script:pending) | Select-Object -Last 1
            if (-not $result) { throw 'Мастер завершился без результата.' }
        } catch {
            $result = @{ state = 'error'; message = $_.Exception.Message }
        } finally {
            $script:ps.Dispose()
            $script:pending = $null
        }
        switch ($result.state) {
            'done' { $form.Close() }
            'consent' {
                $form.Opacity = 1
                $script:plan = $result.plan
                $script:action = 'install'
                $status.Text = 'Для запуска нужны следующие компоненты.'
                Set-ConsentText $script:plan
                $pick.Enabled = $script:plan.model
                $install.Text = 'Скачать и установить'
                $install.Enabled = $true
            }
            'error' {
                $form.Opacity = 1
                $status.Text = 'Подготовка прервана.'
                if ($script:plan -and $script:plan.model -and $script:taskMode -eq 'install') {
                    $pick.Enabled = $true
                    $script:action = 'install'
                } else {
                    $script:action = 'retry'
                }
                $details.Text = $result.message + "`r`n`r`nПодробности можно посмотреть в журнале."
                $install.Text = 'Повторить'
                $install.Enabled = $true
            }
        }
    })
    $form.add_FormClosing({
        param($sender, $eventArgs)
        if ($script:pending -and $script:taskMode -eq 'install') { $eventArgs.Cancel = $true }
    })
    $form.add_Shown({ Start-Stage 'check' })
    try {
        [void]$form.ShowDialog()
    } finally {
        $timer.Dispose()
        if ($script:pending) {
            $script:ps.Stop()
            $script:ps.Dispose()
        }
        $form.Dispose()
    }
}

$mutex = $null
$locked = $false
try {
    $data = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'GameTranslator'
    if (-not [IO.Path]::IsPathRooted($data)) { throw 'Windows не вернула путь к локальным данным пользователя.' }
    [void][IO.Directory]::CreateDirectory($data)
    $exe = $env:GAME_TRANSLATOR_LAUNCH_EXE
    $app = Join-Path $data 'apps\@APP_BUILD@'
    $payload = '@APP_PAYLOAD@'
    $messages = New-Object 'Collections.Concurrent.ConcurrentQueue[string]'
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $mutex = New-Object Threading.Mutex($false, "Local\GameTranslatorSetup-$identity")
    try { $locked = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $locked = $true }
    if ($locked) {
        Invoke-Wizard
    } else {
        [void][Windows.Forms.MessageBox]::Show('Мастер Game Translator уже открыт.', 'Game Translator')
    }
} catch {
    [void][Windows.Forms.MessageBox]::Show($_.Exception.Message, 'Game Translator',
        [Windows.Forms.MessageBoxButtons]::OK, [Windows.Forms.MessageBoxIcon]::Error)
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    if ($mutex) { $mutex.Dispose() }
}
