# Agenda a atualização automática no Windows (horário local):
#   07:00  resultados da noite anterior
#   18:00  lesões e linhas antes dos jogos
# Se o PC estiver desligado no horário, roda assim que ele ligar e você entrar na conta.
# Remover: powershell -ExecutionPolicy Bypass -File agendar.ps1 -Remover
param([switch]$Remover)
$ErrorActionPreference = 'Stop'
$nome = 'Painel NBA'

if ($Remover) {
    Unregister-ScheduledTask -TaskName $nome -Confirm:$false
    "Tarefa '$nome' removida."
    return
}

$python = (Get-Command pythonw.exe).Source
$acao = New-ScheduledTaskAction -Execute $python -Argument "`"$PSScriptRoot\atualizar.py`"" -WorkingDirectory $PSScriptRoot
$gatilhos = '07:00', '18:00' | ForEach-Object { New-ScheduledTaskTrigger -Daily -At $_ }
$opcoes = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 15) -ExecutionTimeLimit (New-TimeSpan -Minutes 20)
Register-ScheduledTask -TaskName $nome -Action $acao -Trigger $gatilhos -Settings $opcoes -Force | Out-Null
"Tarefa '$nome' agendada para 07:00 e 18:00. Resultado de cada execucao: $PSScriptRoot\atualizacao.log"
