# SGAO — Script PowerShell de déploiement des addons sur Odoo K8s existant
# Usage: .\k8s\deploy_addons.ps1 -Namespace "default" -PodName "odoo-pod-xxx" -DbName "sgao_prod"
# ==============================================================================
param(
    [string]$Namespace = "default",
    [string]$PodName   = "",        # Obligatoire : nom exact du pod Odoo
    [string]$DbName    = ""         # Optionnel  : nom de la base Odoo
)

$AddonsLocalPath  = "odoo\addons"
$AddonsRemotePath = "/mnt/extra-addons"

# Couleurs
function Write-Header { Write-Host "`n━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor Cyan }
function Write-OK($msg)   { Write-Host "   ✓ $msg" -ForegroundColor Green }
function Write-WARN($msg) { Write-Host "   ⚠️  $msg" -ForegroundColor Yellow }
function Write-ERR($msg)  { Write-Host "   ❌ $msg" -ForegroundColor Red }
function Write-Step($n, $msg) { Write-Host "`n[$n/5] $msg" -ForegroundColor Cyan }

Write-Header
Write-Host "  SGAO — Déploiement Addons → Odoo K8s Existant" -ForegroundColor Cyan
Write-Header

# ── Vérifications préalables ──────────────────────────────────────────────────
if (-not $PodName) {
    Write-ERR "Nom du pod non spécifié."
    Write-Host "   Usage: .\k8s\deploy_addons.ps1 -Namespace '<ns>' -PodName '<pod>' -DbName '<db>'"
    Write-Host ""
    Write-WARN "Pods disponibles dans le namespace '$Namespace' :"
    kubectl get pods -n $Namespace
    exit 1
}

$SkipInstall = $false
if (-not $DbName) {
    Write-WARN "Nom de base de données non spécifié. Installation CLI ignorée."
    Write-WARN "Installez manuellement via l'interface Odoo Web."
    $SkipInstall = $true
}

# ── [1/5] Vérifier que le pod est Running ────────────────────────────────────
Write-Step "1" "Vérification du pod '$PodName'..."
$PodStatus = kubectl get pod $PodName -n $Namespace --no-headers -o custom-columns=STATUS:.status.phase 2>$null
if ($PodStatus -ne "Running") {
    Write-ERR "Le pod '$PodName' n'est pas en état Running (état : $PodStatus)"
    exit 1
}
Write-OK "Pod Running"

# ── [2/5] Vérifier les dépendances Python ────────────────────────────────────
Write-Step "2" "Vérification des dépendances Python..."

$JoseOk = kubectl exec -n $Namespace $PodName -- python3 -c "import jose; print('ok')" 2>$null
$OpenaiOk = kubectl exec -n $Namespace $PodName -- python3 -c "import openai; print('ok')" 2>$null

if ($JoseOk -ne "ok") {
    Write-WARN "python-jose manquant — installation en cours..."
    kubectl exec -n $Namespace $PodName -- pip install "python-jose[cryptography]" --quiet
    Write-OK "python-jose installé"
} else {
    Write-OK "python-jose déjà présent"
}

if ($OpenaiOk -ne "ok") {
    Write-WARN "openai manquant — installation en cours..."
    kubectl exec -n $Namespace $PodName -- pip install "openai>=1.0.0" --quiet
    Write-OK "openai installé"
} else {
    Write-OK "openai déjà présent"
}

# ── [3/5] Copier les addons ───────────────────────────────────────────────────
Write-Step "3" "Copie des addons SGAO vers le pod..."

$Addons = @(
    "auth_oidc",
    "sgao_auth",
    "sgao_base",
    "sgao_opportunite",
    "sgao_fiche_dao",
    "sgao_chatbot",
    "sgao_veille_ia",
    "sgao_frontend"
)

foreach ($Addon in $Addons) {
    $LocalPath  = "$AddonsLocalPath\$Addon"
    $RemotePath = "${Namespace}/${PodName}:${AddonsRemotePath}/${Addon}"

    if (-not (Test-Path $LocalPath)) {
        Write-ERR "Dossier non trouvé : $LocalPath"
        continue
    }

    Write-Host -NoNewline "   📦 Copie de $Addon..."
    kubectl cp $LocalPath $RemotePath 2>$null
    Write-Host " ✓" -ForegroundColor Green
}

# ── [4/5] Vérification ────────────────────────────────────────────────────────
Write-Step "4" "Vérification des addons copiés dans le pod..."
$RemoteAddons = kubectl exec -n $Namespace $PodName -- ls $AddonsRemotePath 2>$null

foreach ($Addon in $Addons) {
    if ($RemoteAddons -match $Addon) {
        Write-OK $Addon
    } else {
        Write-ERR "$Addon — non trouvé dans le pod"
    }
}

# ── [5/5] Installer les modules ───────────────────────────────────────────────
Write-Step "5" "Installation des modules Odoo..."

if ($SkipInstall) {
    Write-WARN "Installation ignorée (DbName non fourni)."
    Write-Host "   Installez manuellement via : Odoo → Paramètres → Mode développeur → Applications" -ForegroundColor Cyan
} else {
    Write-Host "   Lancement de l'installation sur la base '$DbName'..."
    kubectl exec -n $Namespace $PodName -- odoo `
        -d $DbName `
        --update=auth_oidc,sgao_base,sgao_auth,sgao_opportunite,sgao_fiche_dao,sgao_chatbot,sgao_veille_ia,sgao_frontend `
        --stop-after-init `
        --no-http
    Write-OK "Installation terminée"
}

Write-Host ""
Write-Header
Write-Host "  ✅ Déploiement SGAO terminé !" -ForegroundColor Green
Write-Header
Write-Host ""
Write-Host "  Consultez les logs : kubectl logs -f $PodName -n $Namespace" -ForegroundColor Cyan
