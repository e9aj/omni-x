# Hosted-only, opt-in experiment. No product binary is modified or distributed.
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    $env:OMNIX_LPAC_CPYTHON_EXPERIMENT -ne '1' -or -not $env:RUNNER_TEMP) {
    throw 'A GitHub-hosted Windows experiment is required.'
}
function Invoke-CheckedCommand {
    param([string]$Executable, [string[]]$Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed with exit code $LASTEXITCODE." }
}
function Invoke-ExperimentalBuild {
    param([string]$Stage, [string[]]$Arguments)
    if ($env:OMNIX_LPAC_MANIFEST_ID3 -ne '1' -and $env:OMNIX_LPAC_NO_DLL_MANIFEST -ne '1' -and
        $env:OMNIX_LPAC_COMMON_CONTROLS_EXPERIMENT -ne '1') {
        Invoke-CheckedCommand $msbuild $Arguments
        return
    }
    & $msbuild @Arguments *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Experimental manifest build: stage=$Stage result=failed"
        throw 'Disposable source build failed.'
    }
    Write-Host "Experimental manifest build: stage=$Stage result=passed"
}
$version = & python -c 'import sys,struct; print(".".join(map(str,sys.version_info[:3])),struct.calcsize("P"))'
if ($LASTEXITCODE -ne 0 -or $version.Trim() -ne '3.13.17 8') {
    throw 'The experiment requires the pinned 64-bit CPython 3.13.17 packaging interpreter.'
}
# GitHub runners can expose several python.exe applications on PATH. Resolve
# the interpreter that actually passed the version check, as one path.
$python = & python -c 'import sys; print(sys.executable)'
if ($LASTEXITCODE -ne 0 -or $python -isnot [string] -or -not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'The verified Python executable could not be resolved.'
}
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
if (-not (Test-Path -LiteralPath $vswhere -PathType Leaf)) { throw 'Visual Studio discovery unavailable.' }
$msbuild = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -find 'MSBuild\**\Bin\MSBuild.exe' | Select-Object -First 1
if ($LASTEXITCODE -ne 0 -or -not $msbuild) { throw 'Visual Studio C++ build tools unavailable.' }
$workId = [guid]::NewGuid().ToString('N')
$work = Join-Path $env:RUNNER_TEMP ('omnix-cpython-experiment-' + $workId)
$source = Join-Path $work 'cpython'
$zlib = Join-Path $source 'externals\zlib-1.3.1'
$out = Join-Path $work 'out'
$obj = Join-Path $work 'obj'
$created = $false
$experimentFailed = $false
try {
    Invoke-CheckedCommand $python @('-I', 'scripts/cleanup_lpac_cpython_experiment.py', '--action', 'create',
        '--root', $work, '--id', $workId)
    $created = $true
    $env:GIT_TERMINAL_PROMPT = '0'
    function Get-PinnedSource {
        param([string]$Directory, [string]$Repository, [string]$Commit)
        New-Item -ItemType Directory -Path $Directory -Force | Out-Null
        Invoke-CheckedCommand git @('-c', 'credential.helper=', 'init', $Directory)
        Invoke-CheckedCommand git @('-C', $Directory, '-c', 'credential.helper=', 'fetch', '--no-tags', '--depth=1', $Repository, $Commit)
        Invoke-CheckedCommand git @('-C', $Directory, 'checkout', '--detach', 'FETCH_HEAD')
        $actual = & git -C $Directory rev-parse HEAD
        if ($LASTEXITCODE -ne 0 -or $actual.Trim() -ne $Commit) { throw 'Pinned source verification failed.' }
    }
    Get-PinnedSource $source 'https://github.com/python/cpython.git' '64e080d38154391ff2d2caa1161c298bb7cd8f30'
    Get-PinnedSource $zlib 'https://github.com/python/cpython-source-deps.git' '4dc98e1909830e2bdc2a9cc2236e3c5d5037335b'
    if ($env:OMNIX_LPAC_MANIFEST_ID3 -eq '1' -or $env:OMNIX_LPAC_NO_DLL_MANIFEST -eq '1' -or
        $env:OMNIX_LPAC_COMMON_CONTROLS_EXPERIMENT -eq '1') {
        $libffi = Join-Path $source 'externals\libffi-3.4.4'
        Get-PinnedSource $libffi 'https://github.com/python/cpython-bin-deps.git' '94cb9a1c7feb608adf2b9f8fe2dbd6925ffbf90d'
    }
    Invoke-CheckedCommand $python @('scripts/prepare_lpac_cpython_source.py', '--source', $source)
    $project = Join-Path $source 'PCbuild\pythoncore.vcxproj'
    # CPython's pcbuild.proj builds _freeze_module first to generate getpath.h
    # and the other frozen headers required by pythoncore. Keep that ordering.
    # KillPython and signing must remain disabled. All output stays under runner temporary storage.
    $common = @('/nologo', '/m:2', '/t:Build', '/p:Configuration=Release', '/p:Platform=x64',
        '/p:KillPython=false', '/p:SupportSigning=false', '/p:IncludeExternals=true',
        "/p:Py_OutDir=$out", "/p:Py_IntDir=$obj", "/p:PythonForBuild=$python")
    Invoke-ExperimentalBuild 'freeze' (@((Join-Path $source 'PCbuild\_freeze_module.vcxproj')) + $common)
    Invoke-ExperimentalBuild 'core' (@($project) + $common)
    # The same pinned resource script is used by _socket. Build it from source
    # too, so the comparison can proceed past the next observed loader failure.
    $socketProject = Join-Path $source 'PCbuild\_socket.vcxproj'
    Invoke-ExperimentalBuild 'socket' (@($socketProject) + $common + @('/p:BuildProjectReferences=false'))
    $core = Join-Path $out 'amd64\python313.dll'
    $socket = Join-Path $out 'amd64\_socket.pyd'
    if (-not (Test-Path -LiteralPath $core -PathType Leaf) -or
        -not (Test-Path -LiteralPath $socket -PathType Leaf)) { throw 'Experimental runtime was not built.' }
    $bundle = (Resolve-Path -LiteralPath 'dist/omnix-backend').Path
    if ($env:OMNIX_LPAC_MANIFEST_ID3 -eq '1' -or $env:OMNIX_LPAC_NO_DLL_MANIFEST -eq '1' -or
        $env:OMNIX_LPAC_COMMON_CONTROLS_EXPERIMENT -eq '1') {
        $ctypesProject = Join-Path $source 'PCbuild\_ctypes.vcxproj'
        Invoke-ExperimentalBuild 'ctypes' (@($ctypesProject) + $common + @('/p:BuildProjectReferences=false'))
        $ctypes = Join-Path $out 'amd64\_ctypes.pyd'
        if (-not (Test-Path -LiteralPath $ctypes -PathType Leaf)) { throw 'Experimental ctypes extension was not built.' }
        if ($env:OMNIX_LPAC_NO_DLL_MANIFEST -eq '1' -or $env:OMNIX_LPAC_COMMON_CONTROLS_EXPERIMENT -eq '1') {
            # Build the probe entry point separately. It is never used in the
            # product package and runs only against fixed synthetic fixtures.
            $toolVersion = & $python -c 'import importlib.metadata; print(importlib.metadata.version("PyInstaller"))'
            if ($LASTEXITCODE -ne 0 -or $toolVersion.Trim() -ne '6.22.3') { throw 'Pinned packaging tool required.' }
            $boundaryRoot = Join-Path $work 'boundary-build'
            $previousCache = $env:PYINSTALLER_CONFIG_DIR
            try {
                $env:PYINSTALLER_CONFIG_DIR = Join-Path $boundaryRoot 'cache'
                & $python -m PyInstaller --clean --noconfirm --noupx --onedir --name omnix-backend --paths src `
                    --distpath (Join-Path $boundaryRoot 'dist') --workpath (Join-Path $boundaryRoot 'work') `
                    --specpath (Join-Path $boundaryRoot 'spec') scripts/lpac_narrow_boundary_entry.py *> $null
                if ($LASTEXITCODE -ne 0) { throw 'Disposable boundary worker build failed.' }
            } finally {
                $env:PYINSTALLER_CONFIG_DIR = $previousCache
            }
            $boundaryBundle = Join-Path $boundaryRoot 'dist\omnix-backend'
            $comparison = @('scripts/check_lpac_no_dll_manifest.py', '--bundle', $bundle, '--core', $core,
                '--socket', $socket, '--ctypes', $ctypes, '--boundary-bundle', $boundaryBundle,
                '--destination', (Join-Path $work 'experimental-bundle'))
            if ($env:OMNIX_LPAC_COMMON_CONTROLS_EXPERIMENT -eq '1') {
                $comparison += @('--manifest', (Join-Path $source 'PC\python.manifest'))
            }
            Invoke-CheckedCommand $python $comparison
        } else {
            Invoke-CheckedCommand $python @('scripts/check_lpac_manifest_id3.py', '--bundle', $bundle, '--core', $core,
                '--socket', $socket, '--ctypes', $ctypes, '--manifest', (Join-Path $source 'PC\python.manifest'),
                '--destination', (Join-Path $work 'experimental-bundle'))
        }
    } else {
        Invoke-CheckedCommand $python @('scripts/check_lpac_experimental_core.py', '--bundle', $bundle, '--core', $core, '--socket', $socket,
            '--destination', (Join-Path $work 'experimental-bundle'))
    }
} catch {
    $experimentFailed = $true
    throw
} finally {
    if ($created) {
        & $python -I scripts/cleanup_lpac_cpython_experiment.py --action remove --root $work --id $workId
        if ($LASTEXITCODE -ne 0) {
            if ($experimentFailed) {
                Write-Warning 'Disposable experiment cleanup was unverified.'
            } else {
                throw 'Disposable experiment cleanup was unverified.'
            }
        }
    }
}
