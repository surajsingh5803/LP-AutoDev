# LP AutoDev 0.3.0 setup: official CLI login is the owner's manual step.
$ErrorActionPreference='Stop'
Write-Host 'LP AutoDev — Windows quick setup' -ForegroundColor Cyan
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw 'Install Python 3.10+ first.' }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'Install Git for Windows first.' }
python -m pip install -e .
if (-not (Get-Command codex -ErrorAction SilentlyContinue)) {
  if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { throw 'Install Node.js/npm to add Codex CLI.' }
  npm install -g '@openai/codex'
}
Write-Host 'Sign in with Codex (once): codex login' -ForegroundColor Yellow
Write-Host 'To use Claude Code, install it separately and run: claude auth login' -ForegroundColor Yellow
python -m lp_autodev doctor
Write-Host 'After signing in, launch: python -m lp_autodev dashboard' -ForegroundColor Cyan