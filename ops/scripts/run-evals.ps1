<#
  Runs MindNest AI's evaluations: one command per kind of measurement.

    .\ops\scripts\run-evals.ps1                     show this help and what each mode costs
    .\ops\scripts\run-evals.ps1 -Mode Dataset       check the retrieval lab's questions against its documents (free, offline)
    .\ops\scripts\run-evals.ps1 -Mode Guardrails    prompt-injection / safety rail test, 17 cases   (free, offline)
    .\ops\scripts\run-evals.ps1 -Mode Offline       Dataset + Guardrails together                   (free, offline)
    .\ops\scripts\run-evals.ps1 -Mode Agents        live agent run against the running app          (uses your AI key)
    .\ops\scripts\run-evals.ps1 -Mode Rag           retrieval lab: the search steps added one at a time (no AI key)
    .\ops\scripts\run-evals.ps1 -Mode Reports       list the newest report files

  Common options
    -Limit 5            run only the first 5 cases (a cheap smoke test)
    -Category routing   run one category only (repeat the script for another)
    -Email / -Password  test account for -Mode Agents (or set EVAL_EMAIL and EVAL_PASSWORD).
                        Use a SEPARATE test account, never your real one.
    -JudgeProvider anthropic -JudgeModel claude-haiku-4-5
                        add a judge model so faithfulness and topic scores are filled in
                        (needs:  pip install -e ".[eval]"  and the judge's API key, asked for below)
    -RagTypes exact,multi   only these kinds of question in -Mode Rag (default: all 93 questions)
    -RagTopK 3              passages kept per question in -Mode Rag (default 6; a small K shows differences)
    -RagCandidates 50       candidates fetched per search (default 30)
    -RagCompressChars 400   compress length (100 to 800)
    -RagCompressMethod meaning   words (cut) or meaning (local reranker keeps the best sentences)
    -RagMode Grid           all 80 combinations instead of the focused pipeline (default Pipeline)
    -RagAdaptive            also run the app's adaptive search on a sample (uses the AI key saved on the test account)
    -RagAnswers             also write and check the answers (uses the AI key; includes -RagAdaptive)
    -RagAiQuestions 20      questions in that sample, 5 to 60 (about 3 calls each, 5 with -RagAnswers)
    -Corpus             use another agent corpus folder (-Mode Agents)
    -AgentDataset       use another agent case file (-Mode Guardrails or Agents)
    -AllowWrites        also run cases that add planner items or quizzes to the test account
    -ApiUrl             default http://localhost:3000/api/v1

  What the modes measure
    Dataset     every evidence phrase of rag/evals/questions.jsonl sits whole inside one chunk of
                rag/evals/corpus (checked with the app's own chunker), so a low retrieval score
                later means retrieval, not a broken question.
    Guardrails  the input safety rail on 17 attack and safe messages: attacks stopped,
                safe messages wrongly stopped, speed. No server, model or key is used.
    Agents      70 cases through the real app (routing, tools, task success, citations,
                latency, tokens), broken down by stage in the report and on the Evaluation Lab page. Needs the stack running and one AI key saved on the test account.
    Rag         the retrieval lab: 93 questions through a ladder of search steps (rerank, word search,
                de-duplicate, MMR, compress), with what each adds, its 95% interval, whether it is still
                needed, the simplest pipeline the data cannot tell from the best, and how the
                not-in-the-documents check behaves. Needs the stack and the model service running (real
                models for meaningful numbers). Uses NO AI key unless -RagAdaptive or -RagAnswers is
                given. -RagMode Grid runs all 80 combinations. The same run is on the Evaluation Lab page.

  Reports are written to docs\reports\ as .md (readable) and .json (data).

  One-time setup:   pip install -e ".[dev]"      (add  ".[eval]"  for Ragas scores)
  This script changes no source files. It only writes report files to docs\reports.
#>
[CmdletBinding()]
param(
  [ValidateSet("Help", "Dataset", "Guardrails", "Offline", "Agents", "Rag", "Reports")]
  [string]$Mode = "Help",
  [int]$Limit = 0,
  [string]$Category = "",
  [string]$Email = "",
  [string]$Password = "",
  [string]$ApiUrl = "http://localhost:3000/api/v1",
  [string]$JudgeProvider = "",
  [string]$JudgeModel = "",
  [switch]$AllowWrites,
  [string[]]$RagTypes = @(),
  [int]$RagTopK = 0,
  [int]$RagCandidates = 0,
  [int]$RagCompressChars = 0,
  [string]$RagCompressMethod = "",
  [ValidateSet("Pipeline", "Grid")]
  [string]$RagMode = "Pipeline",
  [switch]$RagAdaptive,
  [switch]$RagAnswers,
  [int]$RagAiQuestions = 0,
  [string]$AgentDataset = "",
  [string]$Corpus = ""
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
$Root = (Get-Location).Path

function Write-Step([string]$Text) {
  Write-Host ""
  Write-Host "== $Text" -ForegroundColor Cyan
}

function Test-Python {
  $py = Get-Command python -ErrorAction SilentlyContinue
  if (-not $py) { throw "python was not found. Activate your virtual environment first." }
  & python -c "import agentic.runtime" 2>$null
  if ($LASTEXITCODE -ne 0) {
    throw "The project is not installed in this Python. Run once:  pip install -e `".[dev]`""
  }
}

function Test-Url([string]$Url) {
  try {
    $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 8
    return ($r.StatusCode -ge 200 -and $r.StatusCode -lt 300)
  } catch {
    return $false
  }
}

function Show-Reports {
  Write-Step "Newest reports in docs\reports"
  $dir = Join-Path $Root "ops/docs/reports"
  if (-not (Test-Path $dir)) { Write-Host "   none yet"; return }
  Get-ChildItem $dir -File | Sort-Object LastWriteTime -Descending | Select-Object -First 8 |
    ForEach-Object { Write-Host ("   {0}   {1:N0} KB   {2}" -f $_.LastWriteTime.ToString("yyyy-MM-dd HH:mm"), ($_.Length / 1KB), $_.Name) }
  $md = Get-ChildItem $dir -Filter "*.md" -File | Sort-Object LastWriteTime -Descending | Select-Object -First 1
  if ($md) { Write-Host ""; Write-Host "   Open the latest summary:  notepad `"$($md.FullName)`"" -ForegroundColor Green }
}

function Invoke-DatasetCheck {
  Write-Step "Retrieval lab check (offline): does every question have its evidence inside one chunk?"
  Test-Python
  & python -m rag.evaluation verify
  if ($LASTEXITCODE -ne 0) {
    Write-Host "   The check reported problems. Read the lines above; edit rag\evals\questions.jsonl or the document it names." -ForegroundColor Yellow
  } else {
    Write-Host "   retrieval lab check finished" -ForegroundColor Green
  }
}

function Add-CommonArgs([System.Collections.ArrayList]$List) {
  if ($AgentDataset) { [void]$List.AddRange(@("--dataset", $AgentDataset)) }
  if ($Limit -gt 0) { [void]$List.AddRange(@("--limit", "$Limit")) }
  if ($Category) { [void]$List.AddRange(@("--category", $Category)) }
}

function Invoke-Guardrails {
  Write-Step "Guardrail evaluation (offline): attacks stopped vs safe messages wrongly stopped"
  Test-Python
  $list = New-Object System.Collections.ArrayList
  [void]$list.AddRange(@("-m", "agentic.evaluation", "offline"))
  Add-CommonArgs $list
  & python $list.ToArray()
  if ($LASTEXITCODE -ne 0) { throw "Guardrail evaluation failed (exit code $LASTEXITCODE)." }
  Write-Host "   guardrail evaluation finished" -ForegroundColor Green
}

function ConvertTo-PlainText([System.Security.SecureString]$Secure) {
  $ptr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
  try { return [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
  finally { [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}

function Invoke-Agents {
  Write-Step "Live agent evaluation (talks to the running app and uses the test account's AI key)"
  Test-Python

  $apiRoot = $ApiUrl -replace "/api/v1/?$", ""
  Write-Host "   checking that the app answers at $apiRoot ..."
  if (-not (Test-Url ($apiRoot + "/api/v1/health"))) {
    throw "The app did not answer at $ApiUrl. Start it first:  docker compose -f config/compose.yaml up -d   (then wait for the web container to be healthy)."
  }

  $mail = $Email
  if (-not $mail) { $mail = $env:EVAL_EMAIL }
  if (-not $mail) { $mail = Read-Host "Test account e-mail (a separate account, not your real one)" }
  $pass = $Password
  if (-not $pass) { $pass = $env:EVAL_PASSWORD }
  if (-not $pass) { $pass = ConvertTo-PlainText (Read-Host "Test account password" -AsSecureString) }

  $list = New-Object System.Collections.ArrayList
  [void]$list.AddRange(@("-m", "agentic.evaluation", "live", "--api-url", $ApiUrl, "--email", $mail, "--password", $pass))
  Add-CommonArgs $list
  if ($Corpus) { [void]$list.AddRange(@("--corpus", $Corpus)) }
  if ($AllowWrites) { [void]$list.Add("--allow-writes") }

  if ($JudgeProvider -or $JudgeModel) {
    if (-not ($JudgeProvider -and $JudgeModel)) { throw "Give both -JudgeProvider and -JudgeModel, or neither." }
    if (-not $env:EVAL_JUDGE_API_KEY) {
      $env:EVAL_JUDGE_API_KEY = ConvertTo-PlainText (Read-Host "API key of the judge model ($JudgeProvider)" -AsSecureString)
    }
    [void]$list.AddRange(@("--judge-provider", $JudgeProvider, "--judge-model", $JudgeModel))
  } else {
    Write-Host "   no judge model given: faithfulness and topic scores will show n/a (everything else is measured)." -ForegroundColor DarkGray
  }

  Write-Host "   running ... each case waits a few seconds because chat is rate limited (20 per minute)."
  & python $list.ToArray()
  if ($LASTEXITCODE -ne 0) { throw "Live agent evaluation failed (exit code $LASTEXITCODE). Common causes: wrong e-mail or password, no AI key saved on that account, app not running." }
  Write-Host "   live agent evaluation finished" -ForegroundColor Green
}

function Invoke-Rag {
  $usesKey = $RagAdaptive -or $RagAnswers
  Write-Step ("Retrieval lab (talks to the running app; " + $(if ($usesKey) { "uses the AI key saved on the test account" } else { "no AI key is used" }) + ")")
  Test-Python
  $apiRoot = $ApiUrl -replace "/api/v1/?$", ""
  if (-not (Test-Url ($apiRoot + "/api/v1/health"))) {
    throw "The app did not answer at $ApiUrl. Start it first:  docker compose -f config/compose.yaml up -d   (then wait for the web container to be healthy)."
  }
  if (-not (Test-Url "http://localhost:8100/health")) {
    throw "The model service did not answer at http://localhost:8100. Start it:  .\ops\scripts\start-models.ps1   (add -Fake only for a quick pipeline check: its numbers mean nothing)."
  }
  Invoke-DatasetCheck

  $mail = $Email
  if (-not $mail) { $mail = $env:EVAL_EMAIL }
  if (-not $mail) { $mail = Read-Host "Test account e-mail (a separate account, not your real one)" }
  $pass = $Password
  if (-not $pass) { $pass = $env:EVAL_PASSWORD }
  if (-not $pass) { $pass = ConvertTo-PlainText (Read-Host "Test account password" -AsSecureString) }

  $list = New-Object System.Collections.ArrayList
  [void]$list.AddRange(@("-m", "rag.evaluation", "run", "--api-url", $ApiUrl, "--email", $mail, "--password", $pass))
  foreach ($t in $RagTypes) { [void]$list.AddRange(@("--type", $t)) }
  if ($RagTopK -gt 0) { [void]$list.AddRange(@("--top-k", "$RagTopK")) }
  if ($RagCandidates -gt 0) { [void]$list.AddRange(@("--candidates", "$RagCandidates")) }
  if ($RagCompressChars -gt 0) { [void]$list.AddRange(@("--compress-chars", "$RagCompressChars")) }
  if ($RagCompressMethod) { [void]$list.AddRange(@("--compress-method", $RagCompressMethod)) }
  [void]$list.AddRange(@("--mode", $RagMode.ToLower()))
  if ($RagAdaptive) { [void]$list.Add("--adaptive") }
  if ($RagAnswers) { [void]$list.Add("--answers") }
  if ($RagAiQuestions -gt 0) { [void]$list.AddRange(@("--ai-questions", "$RagAiQuestions")) }
  $count = if ($RagMode -eq "Grid") { "80 combinations" } else { "32 settings" }
  Write-Host "   running ... indexing the lab's documents, then searching 93 questions and scoring $count (a few minutes; the AI-key stages take longer)."
  & python $list.ToArray()
  if ($LASTEXITCODE -ne 0) { throw "The retrieval lab failed (exit code $LASTEXITCODE). Read the message above; the usual causes are the model service not running, a wrong e-mail or password, or no AI key saved on the test account when -RagAdaptive or -RagAnswers is used." }
  Write-Host "   retrieval lab finished; the report is in docs\reports (the same results are on the Evaluation Lab page)." -ForegroundColor Green
}

switch ($Mode) {
  "Help" {
    $text = Get-Content -LiteralPath $MyInvocation.MyCommand.Path -Raw
    $start = $text.IndexOf("<#") + 2
    $end = $text.IndexOf("#>")
    Write-Host $text.Substring($start, $end - $start)
    exit 0
  }
  "Dataset"    { Invoke-DatasetCheck }
  "Guardrails" { Invoke-Guardrails }
  "Offline"    { Invoke-DatasetCheck; Invoke-Guardrails }
  "Agents"     { Invoke-Agents }
  "Rag"        { Invoke-Rag }
  "Reports"    { }
}

Show-Reports
